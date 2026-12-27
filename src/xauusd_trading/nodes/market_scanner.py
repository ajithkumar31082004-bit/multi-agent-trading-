"""Agent 1: Market Scanner node."""

from __future__ import annotations

from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import MARKET_SCANNER_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.risk_math import (
    classify_spread_status,
    compute_data_age_seconds,
    evaluate_news_blackout,
)
from xauusd_trading.schemas import (
    MacroEvent,
    MarketContext,
    NodeStatus,
    TradingState,
    utc_now_iso,
)


def make_market_scanner_node(
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
):
    cfg = settings or get_settings()
    client = llm or get_structured_llm(cfg)

    @with_timeout_and_retry("market_scanner_node", settings=cfg)
    async def market_scanner_node(state: TradingState) -> dict[str, Any]:
        ref_now = state.get("reference_now_utc") or utc_now_iso()
        payload = {
            "symbol": state.get("symbol", cfg.symbol),
            "timestamp_utc": state["timestamp_utc"],
            "reference_now_utc": ref_now,
            "timeframe_data": state["timeframe_data"],
            "macro_events": state.get("macro_events", []),
            "account_state": state.get("account_state", {"equity_usd": cfg.account_equity_usd, "balance_usd": cfg.account_equity_usd}),
            "config": {
                "max_spread_pips": cfg.max_spread_pips,
                "max_slippage_pips": cfg.max_slippage_pips,
                "news_blackout_minutes": cfg.news_blackout_minutes,
                "stale_data_seconds": cfg.stale_data_seconds,
            },
        }
        report = await client.invoke_structured(
            node_name="market_scanner_node",
            system_prompt=MARKET_SCANNER_SYSTEM_PROMPT,
            payload=payload,
            schema=MarketContext,
        )

        # Deterministic safety overlay: never let an LLM miss blackout, spread, or stale timestamps
        events = [MacroEvent.model_validate(e) for e in state.get("macro_events", [])]
        blackout_det, catalysts_det, nearest_det = evaluate_news_blackout(
            ref_now, events, cfg.news_blackout_minutes
        )
        m15_spread = float(state["timeframe_data"]["M15"]["spread"])
        spread_status_det = classify_spread_status(m15_spread, cfg.max_spread_pips)
        age_det = compute_data_age_seconds(state["timestamp_utc"], ref_now)

        report = report.model_copy(
            update={
                "spread_pips": m15_spread,
                "spread_status": spread_status_det,
                "news_blackout_active": report.news_blackout_active or blackout_det,
                "active_macro_catalysts": list(dict.fromkeys(report.active_macro_catalysts + catalysts_det)),
                "minutes_to_nearest_high_impact": nearest_det
                if nearest_det is not None
                else report.minutes_to_nearest_high_impact,
                "data_freshness_seconds": age_det,
            }
        )

        status = (
            NodeStatus.WARNING
            if (report.news_blackout_active or report.spread_pips > cfg.max_spread_pips or age_det > cfg.stale_data_seconds)
            else NodeStatus.OK
        )
        return {
            "reference_now_utc": ref_now,
            "market_context": report.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="market_scanner_node",
                    status=status,
                    summary=report.summary,
                    details={
                        "session": report.session.value,
                        "spread_pips": report.spread_pips,
                        "volatility_regime": report.volatility_regime.value,
                        "news_blackout_active": report.news_blackout_active,
                        "data_freshness_seconds": report.data_freshness_seconds,
                    },
                )
            ],
        }

    return market_scanner_node
