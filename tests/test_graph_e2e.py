"""End-to-end tests for LangGraph StateGraph topology, Veto Gates, checkpointing, and risk overrides."""

from __future__ import annotations

import pytest

from xauusd_trading.config import Settings
from xauusd_trading.graph import build_trading_graph, get_run_config, managed_checkpointer
from xauusd_trading.llm import MockStructuredLLM
from xauusd_trading.mocks import build_scenarios, make_base_xauusd_state
from xauusd_trading.schemas import RiskPlan, TradeAction


@pytest.mark.parametrize(
    ("scenario_name", "expected_status", "expected_trigger"),
    [
        ("happy_path_bullish", "EXECUTED", None),
        ("veto_news_blackout", "NO_TRADE", "NEWS_BLACKOUT_VETO"),
        ("veto_spread_spike", "NO_TRADE", "SPREAD_LIQUIDITY_VETO"),
        ("veto_confluence_conflict", "NO_TRADE", "CONFLUENCE_CONFLICT_VETO"),
        ("veto_stop_hunt", "NO_TRADE", "CONFLUENCE_CONFLICT_VETO"),
        ("veto_stale_data", "NO_TRADE", "STALE_DATA_VETO"),
        ("veto_daily_drawdown", "NO_TRADE", "RISK_LIMIT_VETO"),
        ("veto_post_risk_low_rr", "NO_TRADE", "RISK_LIMIT_VETO"),
    ],
)
async def test_all_scenarios_route_correctly(scenario_name: str, expected_status: str, expected_trigger: str | None):
    settings = Settings(paper_trading=True, llm_provider="mock", checkpoint_backend="memory")
    graph = build_trading_graph(settings=settings)
    state = build_scenarios()[scenario_name]
    result = await graph.ainvoke(state, config=get_run_config(state["run_id"]))

    assert result["final_status"] == expected_status
    veto = result["veto_gate_result"]
    if expected_trigger is None:
        assert veto["passed"] is True
        assert result["execution_order"]["broker_status"] == "FILLED"
        assert result["execution_order"]["mode"] == "dry-run"
        assert result["risk_plan"]["risk_pct"] <= settings.max_risk_per_trade_pct
        assert result["risk_plan"]["rr_ratio"] >= settings.min_risk_reward_ratio
    else:
        assert veto["passed"] is False
        assert expected_trigger in veto["triggered_by"]
        assert result["execution_order"]["broker_status"] == "NO_TRADE"

    # Parallel fan-out nodes must all append into audit_log without overwriting
    logged_nodes = {entry["node"] for entry in result["audit_log"]}
    assert {"market_scanner_node", "liquidity_node", "technical_node", "sentiment_node", "veto_gate_node"}.issubset(
        logged_nodes
    )


async def test_sqlite_checkpointing_persists_state(tmp_path):
    db_file = tmp_path / "test_checkpoints.sqlite"
    settings = Settings(
        paper_trading=True,
        llm_provider="mock",
        checkpoint_backend="sqlite",
        checkpoint_sqlite_path=str(db_file),
    )
    state = make_base_xauusd_state("sqlite-thread-1")
    async with managed_checkpointer(settings) as saver:
        graph = build_trading_graph(settings=settings, checkpointer=saver)
        out = await graph.ainvoke(state, config=get_run_config("sqlite-thread-1"))
        assert out["final_status"] == "EXECUTED"

        snap = await graph.aget_state(get_run_config("sqlite-thread-1"))
        assert snap.values["final_status"] == "EXECUTED"
        assert snap.values["symbol"] == "XAU/USD"
    assert db_file.exists()


async def test_llm_cannot_bypass_deterministic_risk_limits():
    """Even if a compromised/hallucinating LLM approves an oversized 10% risk plan, math overrides it."""

    class RecklessLLM(MockStructuredLLM):
        async def invoke_structured(self, *, node_name, system_prompt, payload, schema):
            if schema is RiskPlan:
                return RiskPlan(
                    approved=True,
                    action=TradeAction.BUY,
                    entry_price=2684.40,
                    stop_loss=2676.00,
                    take_profit=2720.00,
                    lot_size=15.0,  # reckless!
                    risk_amount_usd=15000.0,
                    risk_pct=15.0,  # way above 1% cap
                    rr_ratio=4.2,
                    sl_tp_valid=True,
                    daily_drawdown_used_pct=0.25,
                    daily_drawdown_remaining_pct=2.75,
                    max_exposure_check_passed=True,
                    summary="Reckless LLM proposal",
                )
            return await super().invoke_structured(
                node_name=node_name, system_prompt=system_prompt, payload=payload, schema=schema
            )

    settings = Settings(paper_trading=True, max_risk_per_trade_pct=1.0)
    graph = build_trading_graph(settings=settings, llm=RecklessLLM(settings))
    state = make_base_xauusd_state("test-risk-override")
    result = await graph.ainvoke(state, config=get_run_config("test-risk-override"))

    assert result["risk_plan"]["risk_pct"] <= 1.0
    assert result["risk_plan"]["lot_size"] < 15.0
