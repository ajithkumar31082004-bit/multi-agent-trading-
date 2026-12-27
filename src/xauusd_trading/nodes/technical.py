"""Agent 3: Multi-Timeframe Technical Analysis node."""

from __future__ import annotations

from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import TECHNICAL_AGENT_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.schemas import NodeStatus, TechnicalReport, TradingState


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

        report = await client.invoke_structured(
            node_name="technical_node",
            system_prompt=TECHNICAL_AGENT_SYSTEM_PROMPT,
            payload=payload,
            schema=TechnicalReport,
        )
        return {
            "technical_report": report.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="technical_node",
                    status=NodeStatus.OK,
                    summary=report.summary,
                    details={
                        "overall_bias": report.overall_bias.value,
                        "confidence": report.confidence,
                        "action": report.proposed_setup.action.value,
                        "entry": report.proposed_setup.entry_price,
                        "stop_loss": report.proposed_setup.stop_loss,
                        "take_profit": report.proposed_setup.take_profit,
                        "expected_rr": report.proposed_setup.expected_rr,
                    },
                )
            ],
        }

    return technical_node
