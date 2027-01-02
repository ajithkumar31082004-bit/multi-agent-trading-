"""Agent 6: Execution Agent node with idempotent broker routing and slippage bounds."""

from __future__ import annotations

from typing import Any

from xauusd_trading.brokers import BrokerAdapter, get_broker_adapter
from xauusd_trading.brokers.base import BrokerOrderRequest
from xauusd_trading.config import Settings, get_settings
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.risk_math import generate_idempotency_key
from xauusd_trading.schemas import (
    AccountState,
    ExecutionOrder,
    NodeStatus,
    OrderType,
    RiskPlan,
    RunStatus,
    TradeAction,
    TradingState,
)
from xauusd_trading.strategies import extract_agent_strategy_summary


def make_execution_node(
    settings: Settings | None = None,
    broker: BrokerAdapter | None = None,
):
    cfg = settings or get_settings()
    adapter = broker or get_broker_adapter(cfg)

    @with_timeout_and_retry("execution_node", settings=cfg)
    async def execution_node(state: TradingState) -> dict[str, Any]:
        plan = RiskPlan.model_validate(state["risk_plan"])
        run_id = state.get("run_id", "default-run")
        symbol = state.get("symbol", cfg.symbol)
        account = AccountState.model_validate(
            state.get(
                "account_state",
                {"equity_usd": cfg.account_equity_usd, "balance_usd": cfg.account_equity_usd},
            )
        )

        idem_key = generate_idempotency_key(
            run_id=run_id,
            symbol=symbol,
            action=plan.action,
            entry=plan.entry_price,
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            lot_size=plan.lot_size,
        )

        suite = state.get("strategy_suite")
        bucket = extract_agent_strategy_summary(suite, "Execution Agent")
        trigger_confirmed = bool(suite.get("entry_trigger_confirmed", False)) if isinstance(suite, dict) else True
        trigger_sources = list(suite.get("entry_trigger_sources", [])) if isinstance(suite, dict) else []

        # Defense-in-depth guard: never execute unapproved plans
        if (
            not plan.approved
            or plan.action == TradeAction.HOLD
            or plan.lot_size <= 0
            or plan.entry_price is None
            or plan.stop_loss is None
            or plan.take_profit is None
        ):
            order = ExecutionOrder(
                action=TradeAction.HOLD,
                order_type=OrderType.NONE,
                symbol=symbol,
                idempotency_key=idem_key,
                mode="live" if adapter.is_live else "dry-run",
                broker_provider=adapter.provider_name,
                broker_status="NO_TRADE",
                broker_response={"reason": "RiskPlan not approved for live/paper execution."},
                summary="Execution skipped: RiskPlan not approved.",
            )
            return {
                "execution_order": order.model_dump(mode="json"),
                "final_status": RunStatus.NO_TRADE.value,
                "audit_log": [
                    make_audit_entry(
                        node="execution_node",
                        status=NodeStatus.SKIPPED,
                        summary=order.summary,
                    )
                ],
            }

        # Require candlestick / BOS / ORB entry trigger confirmation when 32-strategy suite is active
        if isinstance(suite, dict) and cfg.require_execution_entry_trigger and not trigger_confirmed:
            order = ExecutionOrder(
                action=TradeAction.HOLD,
                order_type=OrderType.NONE,
                symbol=symbol,
                idempotency_key=idem_key,
                mode="live" if adapter.is_live else "dry-run",
                broker_provider=adapter.provider_name,
                broker_status="NO_TRADE",
                broker_response={"reason": "No candlestick/BOS/ORB entry trigger confirmed."},
                summary="Execution skipped: awaiting candlestick_patterns / BOS / ORB entry trigger.",
            )
            return {
                "execution_order": order.model_dump(mode="json"),
                "final_status": RunStatus.NO_TRADE.value,
                "audit_log": [
                    make_audit_entry(
                        node="execution_node",
                        status=NodeStatus.SKIPPED,
                        summary=order.summary,
                        details={
                            "entry_trigger_confirmed": False,
                            "entry_trigger_sources": trigger_sources,
                            **({"strategy_bucket": bucket} if bucket is not None else {}),
                        },
                    )
                ],
            }

        request = BrokerOrderRequest(
            symbol=symbol,
            action=plan.action,
            order_type=OrderType.MARKET,
            lot_size=plan.lot_size,
            entry_price=plan.entry_price,
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            idempotency_key=idem_key,
            estimated_slippage_pips=account.estimated_slippage_pips,
            max_slippage_pips=cfg.max_slippage_pips,
        )
        result = await adapter.submit_order(request)

        mode_label = "live" if result.mode == "live" else "dry-run"
        executed = result.broker_status in {"FILLED", "ACCEPTED", "DUPLICATE_IGNORED"}
        final_status = RunStatus.EXECUTED if executed else RunStatus.NO_TRADE
        order = ExecutionOrder(
            action=plan.action if executed else TradeAction.HOLD,
            order_type=OrderType.MARKET if executed else OrderType.NONE,
            symbol=symbol,
            entry=result.fill_price or plan.entry_price,
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            lot_size=plan.lot_size if executed else 0.0,
            idempotency_key=idem_key,
            mode=mode_label,
            broker_provider=result.broker_provider,
            slippage_pips=result.slippage_pips,
            slippage_within_bounds=result.slippage_within_bounds,
            broker_order_id=result.broker_order_id,
            broker_status=result.broker_status,
            broker_response=result.raw_response,
            summary=(
                f"{result.broker_status} [{mode_label.upper()}/{result.broker_provider}] "
                f"{plan.action.value} {plan.lot_size:.2f} lots {symbol} @ {result.fill_price or plan.entry_price:.2f} "
                f"(SL={plan.stop_loss:.2f}, TP={plan.take_profit:.2f}, id={result.broker_order_id}, key={idem_key})"
                if executed
                else f"REJECTED [{result.broker_provider}]: {result.raw_response}"
            ),
        )
        details: dict[str, Any] = {
            "mode": order.mode,
            "broker_provider": order.broker_provider,
            "broker_order_id": order.broker_order_id,
            "broker_status": order.broker_status,
            "idempotency_key": order.idempotency_key,
            "slippage_pips": order.slippage_pips,
            "entry_trigger_confirmed": trigger_confirmed,
            "entry_trigger_sources": trigger_sources,
        }
        if bucket is not None:
            details["strategy_bucket"] = bucket
        return {
            "execution_order": order.model_dump(mode="json"),
            "final_status": final_status.value,
            "audit_log": [
                make_audit_entry(
                    node="execution_node",
                    status=NodeStatus.OK if executed else NodeStatus.ERROR,
                    summary=order.summary,
                    details=details,
                )
            ],
        }

    return execution_node
