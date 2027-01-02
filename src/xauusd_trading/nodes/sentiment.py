"""Agent 4: Macro & Sentiment Analysis node."""

from __future__ import annotations

from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.prompts import SENTIMENT_AGENT_SYSTEM_PROMPT
from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.schemas import NodeStatus, SentimentReport, TradingState
from xauusd_trading.strategies import extract_agent_strategy_summary


def make_sentiment_node(
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
):
    cfg = settings or get_settings()
    client = llm or get_structured_llm(cfg)

    @with_timeout_and_retry("sentiment_node", settings=cfg)
    async def sentiment_node(state: TradingState) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbol": state.get("symbol", cfg.symbol),
            "timestamp_utc": state["timestamp_utc"],
            "market_context": state.get("market_context", {}),
            "macro_events": state.get("macro_events", []),
            "macro_inputs": state.get(
                "macro_inputs",
                {
                    "dxy_level": 104.0,
                    "dxy_change_pct": 0.0,
                    "us10y_real_yield_pct": 1.9,
                    "us10y_change_bps": 0.0,
                    "news_headlines": [],
                    "geopolitical_alerts": [],
                },
            ),
        }
        bucket = extract_agent_strategy_summary(state.get("strategy_suite"), "Sentiment Agent")
        if bucket is not None:
            payload["strategy_bucket"] = bucket
        report = await client.invoke_structured(
            node_name="sentiment_node",
            system_prompt=SENTIMENT_AGENT_SYSTEM_PROMPT,
            payload=payload,
            schema=SentimentReport,
        )
        details: dict[str, Any] = {
            "directional_bias": report.directional_bias.value,
            "macro_news_sentiment_score": report.macro_news_sentiment_score,
            "confidence": report.confidence,
            "dxy_correlation_bias": report.dxy_correlation_bias.value,
            "us10y_real_yield_trend": report.us10y_real_yield_trend,
            "geopolitical_safe_haven_flag": report.geopolitical_safe_haven_flag,
        }
        if bucket is not None:
            details["strategy_bucket"] = bucket
        return {
            "sentiment_report": report.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="sentiment_node",
                    status=NodeStatus.OK,
                    summary=report.summary,
                    details=details,
                )
            ],
        }

    return sentiment_node
