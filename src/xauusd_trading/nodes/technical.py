"""Agent 3: Multi-Timeframe Technical Analysis & Multi-Strategy Selection node."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import TECHNICAL_AGENT_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.schemas import (
    BiasDirection,
    NodeStatus,
    ProposedTradeSetup,
    TechnicalReport,
    TradeAction,
    TradingState,
)
from xauusd_trading.strategies import (
    OHLCVBar,
    StrategyRegistry,
    evaluate_multi_strategy,
    extract_agent_strategy_summary,
    load_registry,
)


def _select_candle_series(candle_history: dict[str, list[dict[str, Any]]]) -> tuple[str, list[OHLCVBar]] | None:
    """Pick the highest-resolution non-empty candle history available (M15 -> H1 -> H4 -> D1)."""
    for tf in ("M15", "H1", "H4", "D1"):
        raw = candle_history.get(tf)
        if raw and len(raw) >= 24:
            bars = [OHLCVBar.model_validate(b) for b in raw]
            return tf, bars
    for tf, raw in candle_history.items():
        if raw and len(raw) >= 24:
            bars = [OHLCVBar.model_validate(b) for b in raw]
            return tf, bars
    return None


def make_technical_node(
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
):
    cfg = settings or get_settings()
    client = llm or get_structured_llm(cfg)

    @with_timeout_and_retry("technical_node", settings=cfg)
    async def technical_node(state: TradingState) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbol": state.get("symbol", cfg.symbol),
            "timestamp_utc": state["timestamp_utc"],
            "timeframe_data": state["timeframe_data"],
            "market_context": state.get("market_context", {}),
        }
        if "technical_override" in state:
            payload["technical_override"] = state["technical_override"]

        selection = None
        selected_tf: str | None = None
        candle_history = state.get("candle_history")
        if (
            cfg.enable_multi_strategy
            and "technical_override" not in state
            and isinstance(candle_history, dict)
        ):
            picked = _select_candle_series(candle_history)
            if picked is not None:
                selected_tf, bars = picked
                raw_reg = state.get("strategy_registry")
                if isinstance(raw_reg, dict):
                    registry = StrategyRegistry.model_validate(raw_reg)
                else:
                    registry = load_registry(Path(cfg.strategy_registry_path))
                selection = evaluate_multi_strategy(
                    bars,
                    registry=registry,
                    min_rr=cfg.min_risk_reward_ratio,
                )
                payload["multi_strategy_selection"] = selection.model_dump(mode="json")

        bucket = extract_agent_strategy_summary(state.get("strategy_suite"), "Technical Agent")
        if bucket is not None:
            payload["strategy_bucket"] = bucket

        report = await client.invoke_structured(
            node_name="technical_node",
            system_prompt=TECHNICAL_AGENT_SYSTEM_PROMPT,
            payload=payload,
            schema=TechnicalReport,
        )

        # Deterministic gate: when candle_history is present, auto-trade ONLY passed strategies.
        if selection is not None:
            sig = selection.selected_signal
            serialized_signals = [s.model_dump(mode="json") for s in selection.all_signals]
            if sig is not None and sig.action in (TradeAction.BUY, TradeAction.SELL):
                bias = BiasDirection.BULLISH if sig.action == TradeAction.BUY else BiasDirection.BEARISH
                report = report.model_copy(
                    update={
                        "overall_bias": bias,
                        "confidence": sig.confidence,
                        "confluence_score": round(max(0.0, min(1.0, selection.selected_score)), 2),
                        "selected_strategy": sig.strategy_id,
                        "strategy_signals": serialized_signals,
                        "proposed_setup": ProposedTradeSetup(
                            action=sig.action,
                            entry_price=sig.entry_price,
                            stop_loss=sig.stop_loss,
                            take_profit=sig.take_profit,
                            expected_rr=sig.rr_ratio,
                            invalidation_notes=f"[{selected_tf}/{sig.strategy_id}] {sig.pattern_notes}",
                        ),
                        "summary": f"[{selected_tf}] {selection.summary}",
                    }
                )
            else:
                report = report.model_copy(
                    update={
                        "overall_bias": BiasDirection.NEUTRAL,
                        "confidence": 0.0,
                        "selected_strategy": None,
                        "strategy_signals": serialized_signals,
                        "proposed_setup": ProposedTradeSetup(
                            action=TradeAction.HOLD,
                            invalidation_notes=selection.summary,
                        ),
                        "summary": f"[{selected_tf}] {selection.summary}",
                    }
                )

        details: dict[str, Any] = {
            "overall_bias": report.overall_bias.value,
            "confidence": report.confidence,
            "action": report.proposed_setup.action.value,
            "selected_strategy": report.selected_strategy,
            "entry": report.proposed_setup.entry_price,
            "stop_loss": report.proposed_setup.stop_loss,
            "take_profit": report.proposed_setup.take_profit,
            "expected_rr": report.proposed_setup.expected_rr,
        }
        if bucket is not None:
            details["strategy_bucket"] = bucket
        return {
            "technical_report": report.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="technical_node",
                    status=NodeStatus.OK,
                    summary=report.summary,
                    details=details,
                )
            ],
        }

    return technical_node
