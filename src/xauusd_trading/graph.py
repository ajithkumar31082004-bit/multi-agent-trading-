"""LangGraph StateGraph assembly with parallel fan-out, Veto Gate routing, and checkpointing."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from xauusd_trading.brokers import BrokerAdapter, get_broker_adapter
from xauusd_trading.config import Settings, get_settings
from xauusd_trading.llm import StructuredAgentLLM, get_structured_llm
from xauusd_trading.nodes import (
    make_execution_node,
    make_liquidity_node,
    make_market_scanner_node,
    make_risk_node,
    make_sentiment_node,
    make_secondary_risk_veto_node,
    make_technical_node,
    make_veto_gate_node,
    route_after_post_risk_veto,
    route_after_pre_risk_veto,
    veto_abort_node,
)
from xauusd_trading.schemas import TradingState


def build_trading_graph(
    *,
    settings: Settings | None = None,
    llm: StructuredAgentLLM | None = None,
    broker: BrokerAdapter | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """Build and compile the 6-agent XAU/USD LangGraph workflow.

    Topology:
        START -> market_scanner_node
              -> [liquidity_node, technical_node, sentiment_node]  (parallel fan-out)
              -> veto_gate_node                                    (fan-in)
              -> (if failed) veto_abort_node -> END
              -> (if passed) risk_node -> secondary_risk_veto_node
                                       -> (if failed) veto_abort_node -> END
                                       -> (if passed) execution_node -> END
    """
    cfg = settings or get_settings()
    llm_client = llm or get_structured_llm(cfg)
    broker_adapter = broker or get_broker_adapter(cfg)

    builder = StateGraph(TradingState)

    # Register all 6 specialized agents + deterministic Veto Gates & abort terminal
    builder.add_node("market_scanner_node", make_market_scanner_node(cfg, llm_client))
    builder.add_node("liquidity_node", make_liquidity_node(cfg, llm_client))
    builder.add_node("technical_node", make_technical_node(cfg, llm_client))
    builder.add_node("sentiment_node", make_sentiment_node(cfg, llm_client))
    builder.add_node("veto_gate_node", make_veto_gate_node(cfg))
    builder.add_node("risk_node", make_risk_node(cfg, llm_client))
    builder.add_node("secondary_risk_veto_node", make_secondary_risk_veto_node(cfg))
    builder.add_node("execution_node", make_execution_node(cfg, broker_adapter))
    builder.add_node("veto_abort_node", veto_abort_node)

    # Entry edge
    builder.add_edge(START, "market_scanner_node")

    # Parallel fan-out from market scanner to 3 independent alpha/context agents
    builder.add_edge("market_scanner_node", "liquidity_node")
    builder.add_edge("market_scanner_node", "technical_node")
    builder.add_edge("market_scanner_node", "sentiment_node")

    # Fan-in synchronization at deterministic pre-risk Veto Gate
    builder.add_edge(
        ["liquidity_node", "technical_node", "sentiment_node"],
        "veto_gate_node",
    )

    # Conditional edge #1: Pre-risk Veto Gate
    builder.add_conditional_edges(
        "veto_gate_node",
        route_after_pre_risk_veto,
        {
            "risk_node": "risk_node",
            "veto_abort_node": "veto_abort_node",
        },
    )

    # Risk Management -> Secondary deterministic hard-risk check
    builder.add_edge("risk_node", "secondary_risk_veto_node")

    # Conditional edge #2: Post-risk Veto Gate
    builder.add_conditional_edges(
        "secondary_risk_veto_node",
        route_after_post_risk_veto,
        {
            "execution_node": "execution_node",
            "veto_abort_node": "veto_abort_node",
        },
    )

    # Terminal edges
    builder.add_edge("execution_node", END)
    builder.add_edge("veto_abort_node", END)

    cp = checkpointer if checkpointer is not None else MemorySaver()
    return builder.compile(checkpointer=cp)


@asynccontextmanager
async def managed_checkpointer(
    settings: Settings | None = None,
) -> AsyncIterator[BaseCheckpointSaver]:
    """Async context manager yielding MemorySaver or AsyncSqliteSaver per config."""
    cfg = settings or get_settings()
    if cfg.checkpoint_backend == "sqlite":
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        db_path = Path(cfg.checkpoint_sqlite_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        async with AsyncSqliteSaver.from_conn_string(str(db_path)) as saver:
            await saver.setup()
            yield saver
    else:
        yield MemorySaver()


def get_run_config(thread_id: str, **extra: Any) -> dict[str, Any]:
    """Build LangGraph runnable config with checkpoint thread_id."""
    return {"configurable": {"thread_id": thread_id}, **extra}
