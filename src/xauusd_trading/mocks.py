"""Realistic XAU/USD sample payloads and scenario fixtures for end-to-end paper trading."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from xauusd_trading.schemas import TradingState

BASE_REF_DT = datetime(2026, 12, 27, 13, 30, 0, tzinfo=timezone.utc)  # London/NY Overlap


def _base_timeframes(spread: float = 1.9, m15_volume: float = 2450.0) -> dict[str, dict[str, Any]]:
    """Return realistic bullish-aligned XAU/USD OHLCV + indicator snapshots around $2,684."""
    return {
        "M15": {
            "timeframe": "M15",
            "open": 2681.20,
            "high": 2685.60,
            "low": 2679.80,
            "close": 2684.40,
            "volume": m15_volume,
            "spread": spread,
            "atr_14": 4.20,
            "ema_20": 2681.90,
            "ema_50": 2678.50,
            "ema_200": 2671.40,
            "rsi_14": 61.5,
            "macd_line": 1.42,
            "macd_signal": 0.98,
            "macd_histogram": 0.44,
        },
        "H1": {
            "timeframe": "H1",
            "open": 2676.00,
            "high": 2686.50,
            "low": 2674.20,
            "close": 2684.40,
            "volume": 8920.0,
            "spread": spread,
            "atr_14": 9.80,
            "ema_20": 2677.10,
            "ema_50": 2669.80,
            "ema_200": 2655.30,
            "rsi_14": 63.2,
            "macd_line": 3.85,
            "macd_signal": 2.90,
            "macd_histogram": 0.95,
        },
        "H4": {
            "timeframe": "H4",
            "open": 2665.50,
            "high": 2688.00,
            "low": 2662.10,
            "close": 2684.40,
            "volume": 31200.0,
            "spread": spread,
            "atr_14": 19.40,
            "ema_20": 2668.40,
            "ema_50": 2654.00,
            "ema_200": 2628.60,
            "rsi_14": 60.8,
            "macd_line": 8.10,
            "macd_signal": 6.45,
            "macd_histogram": 1.65,
        },
        "D1": {
            "timeframe": "D1",
            "open": 2658.00,
            "high": 2689.20,
            "low": 2652.40,
            "close": 2684.40,
            "volume": 148500.0,
            "spread": spread,
            "atr_14": 34.50,
            "ema_20": 2648.20,
            "ema_50": 2619.50,
            "ema_200": 2545.80,
            "rsi_14": 59.4,
            "macd_line": 14.30,
            "macd_signal": 11.20,
            "macd_histogram": 3.10,
        },
    }


def make_base_xauusd_state(run_id: str = "demo-happy-bullish") -> TradingState:
    """Create a fresh, valid London/NY overlap XAU/USD bullish setup passing all Veto Gates."""
    snap_ts = (BASE_REF_DT - timedelta(seconds=12)).isoformat()
    ref_ts = BASE_REF_DT.isoformat()
    return {
        "run_id": run_id,
        "symbol": "XAU/USD",
        "timestamp_utc": snap_ts,
        "reference_now_utc": ref_ts,
        "timeframe_data": _base_timeframes(spread=1.9),
        "macro_events": [
            {
                "event_id": "evt-fomc-later",
                "title": "FOMC Minutes Release",
                "currency": "USD",
                "impact": "high",
                "scheduled_time_utc": (BASE_REF_DT + timedelta(hours=5)).isoformat(),
                "category": "FOMC",
            }
        ],
        "macro_inputs": {
            "dxy_level": 103.45,
            "dxy_change_pct": -0.42,
            "us10y_real_yield_pct": 1.84,
            "us10y_change_bps": -5.5,
            "news_headlines": [
                "Dovish Fed commentary lifts spot gold above $2,680",
                "Treasury yields ease ahead of next week's PCE print",
            ],
            "geopolitical_alerts": [
                "Safe-haven demand steady amid heightened regional tensions",
            ],
        },
        "account_state": {
            "equity_usd": 100_000.0,
            "balance_usd": 100_000.0,
            "daily_realized_pnl_usd": -250.0,
            "daily_unrealized_pnl_usd": 0.0,
            "daily_drawdown_pct": 0.25,
            "open_xauusd_positions": 0,
            "open_exposure_lots": 0.0,
            "estimated_slippage_pips": 0.3,
        },
        "audit_log": [],
    }


def build_scenarios() -> dict[str, TradingState]:
    """Return a suite of realistic XAU/USD test scenarios exercising every Veto Gate rule."""
    scenarios: dict[str, TradingState] = {}

    # 1. Happy path — Bullish BUY executed cleanly in paper mode
    scenarios["happy_path_bullish"] = make_base_xauusd_state("scenario-happy-bullish")

    # 2. News Blackout Veto — US CPI print in 15 minutes (+/-30m window)
    news_state = deepcopy(make_base_xauusd_state("scenario-veto-news"))
    news_state["macro_events"].append(
        {
            "event_id": "evt-cpi-live",
            "title": "US Core CPI YoY",
            "currency": "USD",
            "impact": "high",
            "scheduled_time_utc": (BASE_REF_DT + timedelta(minutes=15)).isoformat(),
            "category": "CPI",
        }
    )
    scenarios["veto_news_blackout"] = news_state

    # 3. Spread / Liquidity Veto — Spread spikes to 6.2 pips (> 3.5 max)
    spread_state = deepcopy(make_base_xauusd_state("scenario-veto-spread"))
    spread_state["timeframe_data"] = _base_timeframes(spread=6.2)
    scenarios["veto_spread_spike"] = spread_state

    # 4. Confluence Conflict Veto — Technical strong bullish vs Sentiment strong bearish (>0.65 each)
    conflict_state = deepcopy(make_base_xauusd_state("scenario-veto-conflict"))
    conflict_state["macro_inputs"] = {
        "dxy_level": 106.20,
        "dxy_change_pct": 0.85,
        "us10y_real_yield_pct": 2.28,
        "us10y_change_bps": 14.0,
        "news_headlines": [
            "Hawkish Fed officials push back on rate cut bets as yields surge",
            "Strong NFP surprise drives hot CPI fears and USD rally",
        ],
        "geopolitical_alerts": [],
    }
    scenarios["veto_confluence_conflict"] = conflict_state

    # 5. Stop-Hunt Veto — Liquidity Agent flags active unconfirmed stop-hunt against BUY
    stophunt_state = deepcopy(make_base_xauusd_state("scenario-veto-stophunt"))
    stophunt_state["liquidity_signals"] = {
        "liquidity_bias": "bearish",
        "stop_hunt_probability": 0.84,
        "active_unconfirmed_stop_hunt": True,
        "stop_hunt_against_direction": "bullish",
    }
    scenarios["veto_stop_hunt"] = stophunt_state

    # 6. Stale Data Veto — Snapshot is 145 seconds old (> 60s threshold)
    stale_state = deepcopy(make_base_xauusd_state("scenario-veto-stale"))
    stale_state["timestamp_utc"] = (BASE_REF_DT - timedelta(seconds=145)).isoformat()
    scenarios["veto_stale_data"] = stale_state

    # 7. Risk Limit Veto (daily drawdown >= 3.0%)
    dd_state = deepcopy(make_base_xauusd_state("scenario-veto-drawdown"))
    dd_state["account_state"]["daily_drawdown_pct"] = 3.15
    dd_state["account_state"]["daily_realized_pnl_usd"] = -3150.0
    scenarios["veto_daily_drawdown"] = dd_state

    # 8. Secondary Post-Risk Veto (R:R drops below 2.0 after ATR SL buffer is applied)
    rr_state = deepcopy(make_base_xauusd_state("scenario-veto-low-rr"))
    rr_state["technical_override"] = {
        "overall_bias": "bullish",
        "confidence": 0.85,
        "action": "BUY",
        "entry_price": 2684.40,
        "stop_loss": 2678.00,
        "take_profit": 2697.50,  # Raw R:R = 2.05, but after $2.10 ATR buffer SL=2675.90 => R:R = 1.54 < 2.0!
    }
    scenarios["veto_post_risk_low_rr"] = rr_state

    return scenarios
