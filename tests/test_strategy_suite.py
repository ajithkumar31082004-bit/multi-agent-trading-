"""Comprehensive tests for the 32-Strategy Institutional XAU/USD Engine."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.graph import build_trading_graph
from xauusd_trading.mocks import make_base_xauusd_state
from xauusd_trading.nodes.execution import make_execution_node
from xauusd_trading.nodes.risk import make_risk_node
from xauusd_trading.risk_math import compute_deterministic_risk_plan
from xauusd_trading.schemas import AccountState, TradeAction
from xauusd_trading.strategies import (
    AGENT_STRATEGY_MAP,
    STRATEGY_DETECTORS,
    InstitutionalStrategyRegistry,
    InstitutionalStrategySignal,
    OHLCVBar,
)
from xauusd_trading.strategies.institutional_sessions import detect_macro_adr_filter
from xauusd_trading.streaming import create_streaming_app


def _make_bars(count: int = 96, *, drift: float = 0.25, start_hour: int = 0) -> list[OHLCVBar]:
    base = datetime(2027, 1, 2, start_hour, 0, tzinfo=timezone.utc)
    bars: list[OHLCVBar] = []
    p = 2675.0
    for i in range(count):
        ts = (base + timedelta(minutes=15 * i)).isoformat()
        o = round(p, 2)
        wave = math.sin(i * 0.35) * 0.8
        delta = drift + wave * 0.25 + (0.5 if i % 5 != 0 else -0.9)
        c = round(o + delta, 2)
        h = round(max(o, c) + 1.3, 2)
        l = round(min(o, c) - 1.1, 2)
        bars.append(OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=1100.0 + (i % 7) * 160.0))
        p = c
    return bars


def _sig(
    name: str,
    category: str,
    tier: str,
    direction: str,
    confidence: float = 0.75,
    *,
    weight: float = 1.0,
    enabled: bool = True,
    key_levels: dict[str, float] | None = None,
) -> InstitutionalStrategySignal:
    return InstitutionalStrategySignal(
        name=name,
        category=category,  # type: ignore[arg-type]
        tier=tier,  # type: ignore[arg-type]
        regime_fit="trending",
        direction=direction,  # type: ignore[arg-type]
        confidence=confidence,
        key_levels=key_levels or {},
        reason=f"Synthetic {name}",
        enabled=enabled,
        weight=weight,
    )


def test_exact_32_strategies_and_agent_buckets():
    assert len(STRATEGY_DETECTORS) == 32
    mapped = [s for bucket in AGENT_STRATEGY_MAP.values() for s in bucket]
    assert len(mapped) == 32
    assert set(mapped) == set(STRATEGY_DETECTORS.keys())
    assert set(AGENT_STRATEGY_MAP.keys()) == {
        "Market Scanner",
        "Liquidity Agent",
        "Technical Agent",
        "Sentiment Agent",
        "Execution Agent",
    }

    bars = _make_bars(96)
    reg = InstitutionalStrategyRegistry()
    snap1 = reg.evaluate(bars, timeframe="M15")
    snap2 = reg.evaluate(bars, timeframe="M15")

    assert len(snap1.signals) == 32
    assert snap1.model_dump() == snap2.model_dump(), "All 32 strategies must be strictly deterministic"

    required_fields = {
        "name",
        "category",
        "tier",
        "regime_fit",
        "direction",
        "confidence",
        "key_levels",
        "reason",
        "enabled",
        "weight",
    }
    for sig in snap1.signals:
        assert set(sig.model_dump().keys()) == required_fields
        assert 0.0 <= sig.confidence <= 1.0

    moon = next(s for s in snap1.signals if s.name == "moon_phases")
    assert moon.tier == "EXP"
    assert moon.weight == 0.0


def test_support_resistance_trap_filter_standalone_vs_corroborated():
    bars = _make_bars(48)

    def _patched_map(sr_dir: str, ob_dir: str) -> dict[str, tuple[object, str]]:
        out: dict[str, tuple[object, str]] = {}
        for name, (_, tier) in STRATEGY_DETECTORS.items():
            if name == "support_resistance":
                out[name] = (lambda b, context=None, weight=0.5, enabled=True, d=sr_dir: _sig("support_resistance", "LEVELS", "C", d, 0.80, weight=weight, enabled=enabled), tier)
            elif name == "order_blocks":
                out[name] = (lambda b, context=None, weight=1.2, enabled=True, d=ob_dir: _sig("order_blocks", "SMC", "B", d, 0.72, weight=weight, enabled=enabled), tier)
            else:
                out[name] = (lambda b, context=None, weight=0.0, enabled=True, n=name, t=tier: _sig(n, "ALT", t, "NEUTRAL", 0.0, weight=weight, enabled=enabled), tier)
        return out

    reg = InstitutionalStrategyRegistry()
    with patch("xauusd_trading.strategies.registry.STRATEGY_DETECTORS", _patched_map("LONG", "NEUTRAL")):
        snap_trap = reg.evaluate(bars, timeframe="M15")
    assert snap_trap.sr_trap_penalized is True
    sr_trap = next(s for s in snap_trap.signals if s.name == "support_resistance")
    assert sr_trap.confidence == pytest.approx(0.40)
    assert "TRAP FILTER" in sr_trap.reason

    with patch("xauusd_trading.strategies.registry.STRATEGY_DETECTORS", _patched_map("LONG", "LONG")):
        snap_ok = reg.evaluate(bars, timeframe="M15")
    assert snap_ok.sr_trap_penalized is False
    sr_ok = next(s for s in snap_ok.signals if s.name == "support_resistance")
    assert sr_ok.confidence == pytest.approx(0.80)


def test_macro_adr_exhaustion_warning_and_neutral_macro():
    # Build Asian bars (00:00-06:45 UTC) with large range ($20) vs small prior days ($22 ADR => >50%)
    bars: list[OHLCVBar] = []
    # Two quiet prior days
    for day_offset in (-2, -1):
        day_base = datetime(2027, 1, 2, 8, 0, tzinfo=timezone.utc) + timedelta(days=day_offset)
        for h in range(4):
            ts = (day_base + timedelta(hours=h)).isoformat()
            bars.append(OHLCVBar(timestamp=ts, open=2670.0, high=2680.0, low=2660.0, close=2672.0, volume=1000.0))
    # Today Asian session expands $18 (90% of $20 ADR)
    today = datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc)
    for i in range(28):
        ts = (today + timedelta(minutes=15 * i)).isoformat()
        hi = 2688.0 if i == 10 else 2675.0
        lo = 2670.0 if i == 2 else 2672.0
        bars.append(OHLCVBar(timestamp=ts, open=2672.0, high=hi, low=lo, close=2674.0, volume=1200.0))

    sig = detect_macro_adr_filter(bars, context={})
    assert sig.key_levels["adr_exhausted"] == 1.0
    assert "ADR" in sig.reason or "exhaust" in sig.reason.lower()
    # Graceful neutral when DXY / US10Y unavailable
    assert sig.direction == "NEUTRAL"


def test_tier_d_anti_indicator_overload_guardrail():
    bars = _make_bars(48)

    def _tier_d_only():
        out = {}
        for name, (_, tier) in STRATEGY_DETECTORS.items():
            if name in ("momentum_trend", "oscillators", "divergences"):
                out[name] = (
                    lambda b, context=None, weight=0.2, enabled=True, n=name: _sig(
                        n, "INDICATORS", "D", "LONG", 0.90, weight=weight, enabled=enabled
                    ),
                    tier,
                )
            else:
                out[name] = (
                    lambda b, context=None, weight=0.0, enabled=True, n=name, t=tier: _sig(
                        n, "ALT", t, "NEUTRAL", 0.0, weight=weight, enabled=enabled
                    ),
                    tier,
                )
        return out

    reg = InstitutionalStrategyRegistry()
    with patch("xauusd_trading.strategies.registry.STRATEGY_DETECTORS", _tier_d_only()):
        snap = reg.evaluate(bars, timeframe="M15")

    assert snap.anti_overload_blocked is True
    assert snap.dominant_direction == "NEUTRAL"
    assert snap.agreeing_ab_count == 0
    assert snap.confluence_score == 0.0
    assert "BLOCKED" in snap.summary


def test_overrides_and_regime_weighting():
    bars = _make_bars(64)
    reg = InstitutionalStrategyRegistry(
        overrides={"asian_range_sweep": {"enabled": False, "weight": 0.0}},
        moon_phases_weight=0.25,
    )
    snap_trend = reg.evaluate(bars, timeframe="M15", force_regime="trending")
    snap_range = reg.evaluate(bars, timeframe="M15", force_regime="ranging")

    assert snap_trend.active_regime == "trending"
    assert snap_range.active_regime == "ranging"
    ar = next(s for s in snap_trend.signals if s.name == "asian_range_sweep")
    assert ar.enabled is False
    assert ar.weight == 0.0
    moon = next(s for s in snap_trend.signals if s.name == "moon_phases")
    assert moon.weight == pytest.approx(0.25)


def test_risk_math_near_news_reduction_and_structural_sl_anchor():
    settings = Settings(
        paper_trading=True,
        max_risk_per_trade_pct=1.0,
        min_risk_reward_ratio=2.0,
        atr_sl_buffer_multiplier=0.5,
    )
    account = AccountState(equity_usd=100_000.0, balance_usd=100_000.0, daily_drawdown_pct=0.0)
    full_plan = compute_deterministic_risk_plan(
        action=TradeAction.BUY,
        entry_price=2684.0,
        raw_stop_loss=2679.0,
        take_profit=2704.0,
        m15_atr_14=4.0,
        account=account,
        settings=settings,
        risk_multiplier=1.0,
    )
    reduced_plan = compute_deterministic_risk_plan(
        action=TradeAction.BUY,
        entry_price=2684.0,
        raw_stop_loss=2679.0,
        take_profit=2704.0,
        m15_atr_14=4.0,
        account=account,
        settings=settings,
        risk_multiplier=0.5,
    )
    assert full_plan.approved is True
    assert reduced_plan.approved is True
    assert reduced_plan.risk_pct <= 0.5 + 1e-6
    assert reduced_plan.lot_size < full_plan.lot_size

    anchored_plan = compute_deterministic_risk_plan(
        action=TradeAction.BUY,
        entry_price=2684.0,
        raw_stop_loss=2680.0,
        take_profit=2708.0,
        m15_atr_14=4.0,
        account=account,
        settings=settings,
        structural_sl_anchor=2678.0,
    )
    assert anchored_plan.stop_loss == pytest.approx(2676.0)  # 2678 - (0.5 * 4.0)


async def test_risk_and_execution_nodes_enforce_near_news_and_entry_trigger():
    from xauusd_trading.nodes.technical import make_technical_node

    settings = Settings(paper_trading=True, llm_provider="mock", require_execution_entry_trigger=True)
    risk_node = make_risk_node(settings)
    tech_node = make_technical_node(settings)
    base_state = make_base_xauusd_state("risk-news-test")
    base_state["market_context"] = {"minutes_to_nearest_high_impact": 60}
    tech_out = await tech_node(base_state)
    base_state["technical_report"] = tech_out["technical_report"]
    risk_out = await risk_node(base_state)
    assert risk_out["risk_plan"]["approved"] is True
    assert risk_out["risk_plan"]["risk_pct"] <= 0.5 + 1e-6
    assert risk_out["audit_log"][0]["details"]["near_news_reduced"] is True

    exec_node = make_execution_node(settings)
    exec_state = {
        **base_state,
        "risk_plan": risk_out["risk_plan"],
        "strategy_suite": {"entry_trigger_confirmed": False, "entry_trigger_sources": []},
    }
    exec_out = await exec_node(exec_state)
    assert exec_out["final_status"] == "NO_TRADE"
    assert exec_out["execution_order"]["broker_status"] == "NO_TRADE"


async def test_graph_attaches_32_strategy_buckets_when_candle_history_provided():
    settings = Settings(paper_trading=True, llm_provider="mock", require_execution_entry_trigger=False)
    graph = build_trading_graph(settings=settings)
    state = make_base_xauusd_state("graph-32-test")
    state["candle_history"] = {"M15": [b.model_dump() for b in _make_bars(96)]}
    state["technical_override"] = {"action": "BUY"}
    out = await graph.ainvoke(state, config={"configurable": {"thread_id": "graph-32-test"}})
    assert "strategy_suite" in out
    assert len(out["strategy_suite"]["signals"]) == 32
    by_node = {e["node"]: e for e in out["audit_log"]}
    assert by_node["market_scanner_node"]["details"]["strategy_bucket"]["agent"] == "Market Scanner"
    assert len(by_node["market_scanner_node"]["details"]["strategy_bucket"]["signals"]) == 6
    assert len(by_node["liquidity_node"]["details"]["strategy_bucket"]["signals"]) == 9
    assert len(by_node["technical_node"]["details"]["strategy_bucket"]["signals"]) == 12
    assert len(by_node["sentiment_node"]["details"]["strategy_bucket"]["signals"]) == 4


def test_streaming_health_and_ws_snapshot_emit_32_signals():
    settings = Settings(paper_trading=True, llm_provider="mock")
    app = create_streaming_app(settings)
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["strategy_engine"]["count"] == 32
    assert body["strategy_engine"]["active_regime"] in {"trending", "ranging", "breakout", "session"}

    with client.websocket_connect("/ws/trading") as ws:
        ws.send_text(json.dumps({"type": "subscribe"}))
        snap = json.loads(ws.receive_text())
    assert snap["type"] == "snapshot"
    assert len(snap["strategySignals"]) == 32
    assert len(snap["strategySuite"]["signals"]) == 32
    assert "asian_high" in snap["strategySuite"]["overlays"]
    assert "vwap" in snap["strategySuite"]["overlays"]
