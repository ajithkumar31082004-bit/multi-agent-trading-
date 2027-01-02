"""Agent 2: Liquidity & Smart Money Concepts (SMC) node."""

from __future__ import annotations

from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import LIQUIDITY_AGENT_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.schemas import LiquidityReport, NodeStatus, TradingState
from xauusd_trading.strategies import extract_agent_strategy_summary


def make_liquidity_node(
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
):
    cfg = settings or get_settings()
    client = llm or get_structured_llm(cfg)

    @with_timeout_and_retry("liquidity_node", settings=cfg)
    async def liquidity_node(state: TradingState) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbol": state.get("symbol", cfg.symbol),
            "timestamp_utc": state["timestamp_utc"],
            "timeframe_data": state["timeframe_data"],
            "market_context": state.get("market_context", {}),
        }
        if "liquidity_signals" in state:
            payload["liquidity_signals"] = state["liquidity_signals"]
        bucket = extract_agent_strategy_summary(state.get("strategy_suite"), "Liquidity Agent")
        if bucket is not None:
            payload["strategy_bucket"] = bucket

        report = await client.invoke_structured(
            node_name="liquidity_node",
            system_prompt=LIQUIDITY_AGENT_SYSTEM_PROMPT,
            payload=payload,
            schema=LiquidityReport,
        )
        status = NodeStatus.WARNING if report.active_unconfirmed_stop_hunt else NodeStatus.OK
        details: dict[str, Any] = {
            "liquidity_bias": report.liquidity_bias.value,
            "stop_hunt_probability": report.stop_hunt_probability,
            "active_unconfirmed_stop_hunt": report.active_unconfirmed_stop_hunt,
            "bsl_count": len(report.bsl_pools),
            "ssl_count": len(report.ssl_pools),
        }
        if bucket is not None:
            details["strategy_bucket"] = bucket
        return {
            "liquidity_report": report.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="liquidity_node",
                    status=status,
                    summary=report.summary,
                    details=details,
                )
            ],
        }

    return liquidity_node
