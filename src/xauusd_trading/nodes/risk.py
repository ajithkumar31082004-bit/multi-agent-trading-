"""Agent 5: Risk Management node (LLM + mandatory deterministic capital-preservation enforcement)."""

from __future__ import annotations

from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import RISK_MANAGEMENT_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.risk_math import build_risk_summary_dict, compute_deterministic_risk_plan
from xauusd_trading.schemas import (
    AccountState,
    NodeStatus,
    RiskPlan,
    TechnicalReport,
    TradingState,
)


def make_risk_node(
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
):
    cfg = settings or get_settings()
    client = llm or get_structured_llm(cfg)

    @with_timeout_and_retry("risk_node", settings=cfg)
    async def risk_node(state: TradingState) -> dict[str, Any]:
        technical = TechnicalReport.model_validate(state["technical_report"])
        setup = technical.proposed_setup
        m15_atr = float(state["timeframe_data"]["M15"]["atr_14"])
        account = AccountState.model_validate(
            state.get(
                "account_state",
                {"equity_usd": cfg.account_equity_usd, "balance_usd": cfg.account_equity_usd},
            )
        )

        payload = {
            "symbol": state.get("symbol", cfg.symbol),
            "proposed_setup": setup.model_dump(),
            "m15_atr_14": m15_atr,
            "account_state": account.model_dump(),
            "risk_limits": {
                "max_risk_per_trade_pct": cfg.max_risk_per_trade_pct,
                "min_risk_reward_ratio": cfg.min_risk_reward_ratio,
                "max_daily_drawdown_pct": cfg.max_daily_drawdown_pct,
                "max_concurrent_positions": cfg.max_concurrent_positions,
                "atr_sl_buffer_multiplier": cfg.atr_sl_buffer_multiplier,
                "contract_size_oz": cfg.contract_size_oz,
                "lot_step": cfg.lot_step,
                "min_lot_size": cfg.min_lot_size,
                "max_lot_size": cfg.max_lot_size,
            },
        }
        # Invoke LLM for schema-validated reasoning (and parity with live LLM deployments)
        llm_plan = await client.invoke_structured(
            node_name="risk_node",
            system_prompt=RISK_MANAGEMENT_SYSTEM_PROMPT,
            payload=payload,
            schema=RiskPlan,
        )

        mc = state.get("market_context") or {}
        nearest_news_min = mc.get("minutes_to_nearest_high_impact")
        near_news = (
            isinstance(nearest_news_min, (int, float))
            and cfg.news_blackout_minutes < nearest_news_min <= cfg.near_news_risk_reduction_minutes
        )
        risk_multiplier = cfg.near_news_risk_multiplier if near_news else 1.0
        suite = state.get("strategy_suite") or {}
        raw_anchor = suite.get("structural_sl_anchor")
        structural_anchor = float(raw_anchor) if isinstance(raw_anchor, (int, float)) else None

        # Deterministic ground-truth override: LLM arithmetic can NEVER bypass hard risk limits
        hard_plan = compute_deterministic_risk_plan(
            action=setup.action,
            entry_price=setup.entry_price,
            raw_stop_loss=setup.stop_loss,
            take_profit=setup.take_profit,
            m15_atr_14=m15_atr,
            account=account,
            settings=cfg,
            risk_multiplier=risk_multiplier,
            structural_sl_anchor=structural_anchor,
        )

        # If the LLM was more conservative (rejected when math approved), honor the stricter decision
        if llm_plan.approved is False and hard_plan.approved is True:
            final_plan = hard_plan.model_copy(
                update={
                    "approved": False,
                    "rejection_reasons": llm_plan.rejection_reasons
                    or ["Risk Agent conservatively rejected trade."],
                    "summary": f"REJECTED (LLM conservative override): {'; '.join(llm_plan.rejection_reasons)}",
                }
            )
        else:
            final_plan = hard_plan

        status = NodeStatus.OK if final_plan.approved else NodeStatus.VETOED
        details = build_risk_summary_dict(final_plan, cfg)
        details["risk_multiplier"] = risk_multiplier
        details["near_news_reduced"] = near_news
        details["structural_sl_anchor"] = structural_anchor
        return {
            "risk_plan": final_plan.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="risk_node",
                    status=status,
                    summary=final_plan.summary + (" [50% near-news risk reduction]" if near_news and final_plan.approved else ""),
                    details=details,
                )
            ],
        }

    return risk_node
