"""Tests for the 7-strategy pattern engine, causal backtester, and LangGraph integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from xauusd_trading.config import Settings
from xauusd_trading.llm import MockStructuredLLM
from xauusd_trading.mocks import make_base_xauusd_state
from xauusd_trading.nodes.technical import make_technical_node
from xauusd_trading.schemas import TradeAction
from xauusd_trading.strategies import (
    ALL_STRATEGIES,
    BacktestGateConfig,
    OHLCVBar,
    StrategyBacktestResult,
    StrategyRegistry,
    backtest_strategy,
    evaluate_multi_strategy,
    run_backtest_suite,
)


def _bars_from_closes(
    closes: list[float],
    *,
    spread: float = 0.6,
    base_vol: float = 1000.0,
    last_vol_mult: float = 1.6,
) -> list[OHLCVBar]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars: list[OHLCVBar] = []
    prev = closes[0] - 0.3
    for i, c in enumerate(closes):
        o = prev
        h = max(o, c) + spread
        l = min(o, c) - spread
        vol = base_vol * (last_vol_mult if i == len(closes) - 1 else 1.0)
        bars.append(
            OHLCVBar(
                timestamp=(start + timedelta(days=i)).isoformat(),
                open=round(o, 2),
                high=round(h, 2),
                low=round(l, 2),
                close=round(c, 2),
                volume=vol,
            )
        )
        prev = c
    return bars


def test_all_twenty_strategies_registered():
    assert set(ALL_STRATEGIES.keys()) == {
        # Batch 1 (7 strategies)
        "cup_and_handle",
        "tight_range_breakout",
        "breakout_retest",
        "bullish_pennant",
        "symmetrical_triangle",
        "inverse_head_and_shoulders",
        "ema_9_21_smc_crossover",
        # Batch 2 SMC & Structure (7 strategies)
        "smc_impulse_correction",
        "open_sweep_po3",
        "ihs_neckline_retest",
        "external_internal_bos",
        "fibonacci_golden_zone",
        "liquidity_sweep_choch",
        "valid_bos_continuation",
        # Batch 3 Price Action, Zones & Sweeps (6 strategies)
        "fvg_ifvg_retest",
        "hh_hl_pullback",
        "sr_level_rejection",
        "supply_demand_zone",
        "trendline_bounce",
        "liquidity_sweep_reversal",
    }


def test_tight_range_breakout_detects_clean_box_breakout():
    # Impulse leg up -> tight 8-bar horizontal range -> decisive breakout close
    closes = [
        2600, 2602, 2601, 2604, 2606, 2605, 2608, 2610, 2612, 2615,
        2614, 2618, 2621, 2624, 2626, 2628,
        2629, 2628.6, 2629.2, 2628.8, 2629.3, 2628.9, 2629.1, 2629.0,
        2633.5,
    ]
    bars = _bars_from_closes(closes, spread=0.5, last_vol_mult=1.8)
    sig = ALL_STRATEGIES["tight_range_breakout"](bars, min_rr=2.0)
    assert sig.action == TradeAction.BUY
    assert sig.stop_loss is not None and sig.stop_loss < sig.entry_price
    assert sig.rr_ratio >= 2.0


def test_cup_and_handle_detects_pattern_breakout():
    closes = [
        2600, 2604, 2608, 2612, 2616, 2620, 2624, 2628, 2632, 2635,  # left run-up
        2640,  # left rim (idx 10)
        2634, 2626, 2618, 2610, 2602, 2595, 2590, 2588,  # cup drop
        2592, 2599, 2607, 2616, 2625, 2633, 2639,  # right rim recovery
        2635, 2631, 2632, 2634, 2638,  # shallow handle
        2645.0,  # breakout
    ]
    bars = _bars_from_closes(closes, spread=0.8, last_vol_mult=1.9)
    sig = ALL_STRATEGIES["cup_and_handle"](bars, min_rr=2.0)
    assert sig.action == TradeAction.BUY
    assert sig.rr_ratio >= 2.0
    assert sig.pattern_level is not None


def test_selector_blocks_unpassed_strategies_and_picks_passed():
    closes = [
        2600, 2602, 2601, 2604, 2606, 2605, 2608, 2610, 2612, 2615,
        2614, 2618, 2621, 2624, 2626, 2628,
        2629, 2628.6, 2629.2, 2628.8, 2629.3, 2628.9, 2629.1, 2629.0,
        2633.5,
    ]
    bars = _bars_from_closes(closes, spread=0.5, last_vol_mult=1.8)

    empty_reg = StrategyRegistry(
        generated_at_utc="2026-12-30T00:00:00Z",
        dataset="unit",
        gate=BacktestGateConfig(),
        results=[],
        passed_strategy_ids=[],
    )
    blocked = evaluate_multi_strategy(bars, registry=empty_reg)
    assert blocked.selected_signal is None
    assert "tight_range_breakout" in blocked.rejected_unpassed_ids

    passed_reg = StrategyRegistry(
        generated_at_utc="2026-12-30T00:00:00Z",
        dataset="unit",
        gate=BacktestGateConfig(),
        results=[
            StrategyBacktestResult(
                strategy_id="tight_range_breakout",
                strategy_name="Tight Range Breakout",
                dataset="unit",
                bars_evaluated=200,
                trades=15,
                wins=8,
                losses=7,
                win_rate=0.533,
                profit_factor=1.85,
                expectancy_r=0.41,
                total_return_r=6.15,
                max_drawdown_r=2.5,
                passed=True,
            )
        ],
        passed_strategy_ids=["tight_range_breakout"],
    )
    allowed = evaluate_multi_strategy(bars, registry=passed_reg)
    assert allowed.selected_signal is not None
    assert allowed.selected_signal.strategy_id == "tight_range_breakout"
    assert allowed.selected_signal.action == TradeAction.BUY


def test_backtest_is_causal_and_computes_suite_scorecard():
    # Construct deterministic multi-wave OHLCV history
    closes = [2600.0 + (i * 0.45) + ((i % 7) - 3) * 1.6 for i in range(120)]
    bars = _bars_from_closes(closes, spread=1.0)
    res_full, trades_full = backtest_strategy("tight_range_breakout", bars, dataset="synth", min_rr=2.0)
    assert res_full.bars_evaluated == 120
    assert res_full.trades == len(trades_full)

    # Appending extreme future bars must not retroactively alter trades closed before bar 120
    bars_extended = bars + _bars_from_closes([3500.0, 2000.0, 4000.0], spread=1.0)
    _, trades_ext = backtest_strategy("tight_range_breakout", bars_extended, dataset="synth", min_rr=2.0)
    early_full = [(t.entry_idx, t.exit_idx, t.r_multiple) for t in trades_full if t.exit_idx < 119]
    early_ext = [(t.entry_idx, t.exit_idx, t.r_multiple) for t in trades_ext if t.exit_idx < 119]
    assert early_full == early_ext

    suite = run_backtest_suite(bars, dataset="synth")
    assert len(suite.results) == 20


@pytest.mark.asyncio
async def test_technical_node_gates_trade_by_passed_registry():
    closes = [
        2600, 2602, 2601, 2604, 2606, 2605, 2608, 2610, 2612, 2615,
        2614, 2618, 2621, 2624, 2626, 2628,
        2629, 2628.6, 2629.2, 2628.8, 2629.3, 2628.9, 2629.1, 2629.0,
        2633.5,
    ]
    bars = [b.model_dump(mode="json") for b in _bars_from_closes(closes, spread=0.5, last_vol_mult=1.8)]
    cfg = Settings(llm_provider="mock", enable_multi_strategy=True)
    node = make_technical_node(settings=cfg, llm=MockStructuredLLM(cfg))

    # Case 1: Empty registry blocks automatic trade even when pattern fires
    state_blocked = make_base_xauusd_state("ms-blocked")
    state_blocked["candle_history"] = {"M15": bars}
    state_blocked["strategy_registry"] = {
        "generated_at_utc": "2026-12-30T00:00:00Z",
        "dataset": "unit",
        "gate": BacktestGateConfig().model_dump(mode="json"),
        "results": [],
        "passed_strategy_ids": [],
    }
    out_blocked = await node(state_blocked)
    assert out_blocked["technical_report"]["proposed_setup"]["action"] == "HOLD"
    assert out_blocked["technical_report"]["selected_strategy"] is None

    # Case 2: Passing registry allows automatic selection of tight_range_breakout
    state_passed = make_base_xauusd_state("ms-passed")
    state_passed["candle_history"] = {"M15": bars}
    state_passed["strategy_registry"] = {
        "generated_at_utc": "2026-12-30T00:00:00Z",
        "dataset": "unit",
        "gate": BacktestGateConfig().model_dump(mode="json"),
        "results": [
            {
                "strategy_id": "tight_range_breakout",
                "strategy_name": "Tight Range Breakout",
                "dataset": "unit",
                "bars_evaluated": 200,
                "trades": 15,
                "wins": 8,
                "losses": 7,
                "win_rate": 0.533,
                "profit_factor": 1.85,
                "expectancy_r": 0.41,
                "total_return_r": 6.15,
                "max_drawdown_r": 2.5,
                "passed": True,
            }
        ],
        "passed_strategy_ids": ["tight_range_breakout"],
    }
    out_passed = await node(state_passed)
    assert out_passed["technical_report"]["proposed_setup"]["action"] == "BUY"
    assert out_passed["technical_report"]["selected_strategy"] == "tight_range_breakout"
    assert len(out_passed["technical_report"]["strategy_signals"]) == 20


def test_batch2_open_sweep_po3_detects_bullish_reclaim():
    # Uptrend above EMA-21 -> sweeps below bar[-4].open -> reclaims bullishly above open
    closes = [2600 + i * 0.8 for i in range(22)]
    bars = _bars_from_closes(closes, spread=0.5)
    anchor_open = bars[-1].close
    bars.append(OHLCVBar(timestamp="2026-02-01T00:00:00+00:00", open=anchor_open, high=anchor_open + 0.8, low=anchor_open - 0.6, close=anchor_open + 0.2, volume=1000))
    bars.append(OHLCVBar(timestamp="2026-02-01T01:00:00+00:00", open=anchor_open + 0.2, high=anchor_open + 0.4, low=anchor_open - 2.4, close=anchor_open - 1.1, volume=1400))
    bars.append(OHLCVBar(timestamp="2026-02-01T02:00:00+00:00", open=anchor_open - 1.1, high=anchor_open + 0.1, low=anchor_open - 2.0, close=anchor_open - 0.3, volume=1200))
    bars.append(OHLCVBar(timestamp="2026-02-01T03:00:00+00:00", open=anchor_open - 0.3, high=anchor_open + 2.2, low=anchor_open - 0.6, close=anchor_open + 1.9, volume=1900))
    sig = ALL_STRATEGIES["open_sweep_po3"](bars, min_rr=2.0)
    assert sig.action == TradeAction.BUY
    assert sig.rr_ratio >= 2.0


def test_batch3_liquidity_sweep_reversal_detects_ssl_reclaim():
    # Equal lows around 2595 -> sweep spike down to 2592 -> bullish reclaim close above 2596
    closes = [
        2610, 2608, 2605, 2601, 2598, 2596.0, 2599, 2603, 2606, 2604,
        2601, 2598, 2596.2, 2600, 2604, 2607, 2605, 2602, 2599, 2596.1,
        2600, 2603, 2601, 2599, 2597.5, 2597.0,
    ]
    bars = _bars_from_closes(closes, spread=0.6)
    bars.append(
        OHLCVBar(
            timestamp="2026-02-10T00:00:00+00:00",
            open=2596.8,
            high=2597.2,
            low=2592.0,
            close=2594.8,
            volume=1800,
        )
    )
    bars.append(
        OHLCVBar(
            timestamp="2026-02-10T01:00:00+00:00",
            open=2594.8,
            high=2599.2,
            low=2593.5,
            close=2598.8,
            volume=2200,
        )
    )
    sig = ALL_STRATEGIES["liquidity_sweep_reversal"](bars, min_rr=2.0)
    assert sig.action == TradeAction.BUY
    assert sig.rr_ratio >= 2.0
