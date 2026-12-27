"""Unit tests for deterministic pre-risk and post-risk Veto Gate edge cases."""

from __future__ import annotations

from copy import deepcopy

from xauusd_trading.config import Settings
from xauusd_trading.mocks import make_base_xauusd_state
from xauusd_trading.nodes.veto_gate import evaluate_post_risk_veto, evaluate_pre_risk_veto
from xauusd_trading.schemas import RiskPlan, TradeAction


def test_pre_risk_veto_thin_asian_liquidity():
    cfg = Settings(block_thin_asian_liquidity=True, max_spread_pips=3.5)
    state = make_base_xauusd_state()
    state["market_context"] = {
        "session": "Asian",
        "volatility_regime": "low",
        "spread_pips": 3.2,
        "spread_status": "elevated",
        "thin_liquidity": True,
        "abnormal_slippage_risk": False,
        "active_macro_catalysts": [],
        "news_blackout_active": False,
        "data_freshness_seconds": 5.0,
        "summary": "thin asian",
    }
    state["liquidity_report"] = {
        "stop_hunt_probability": 0.2,
        "active_unconfirmed_stop_hunt": False,
        "stop_hunt_against_direction": "neutral",
        "liquidity_bias": "bullish",
        "summary": "ok",
    }
    state["technical_report"] = {
        "timeframe_analysis": {},
        "overall_bias": "bullish",
        "confidence": 0.8,
        "bos_choch_summary": "ok",
        "rsi_14": 58.0,
        "macd_summary": "ok",
        "ema_20_50_200_alignment": "bullish_stack",
        "proposed_setup": {
            "action": "BUY",
            "entry_price": 2684.4,
            "stop_loss": 2678.0,
            "take_profit": 2705.0,
            "expected_rr": 3.2,
        },
        "confluence_score": 0.8,
        "summary": "ok",
    }
    state["sentiment_report"] = {
        "dxy_correlation_bias": "bullish",
        "us10y_real_yield_trend": "falling",
        "macro_news_sentiment_score": 0.5,
        "geopolitical_safe_haven_flag": False,
        "directional_bias": "bullish",
        "confidence": 0.75,
        "summary": "ok",
    }
    res = evaluate_pre_risk_veto(state, cfg)
    assert res.passed is False
    assert "SPREAD_LIQUIDITY_VETO" in res.triggered_by


def test_post_risk_veto_blocks_invalid_sl_and_zero_lots():
    cfg = Settings(min_risk_reward_ratio=2.0, max_risk_per_trade_pct=1.0)
    state = deepcopy(make_base_xauusd_state())
    bad_plan = RiskPlan(
        approved=True,  # simulate bad upstream flag
        action=TradeAction.BUY,
        entry_price=2684.40,
        stop_loss=2690.00,  # INVALID for BUY (SL > entry)
        take_profit=2705.00,
        lot_size=0.0,  # INVALID zero lot
        risk_amount_usd=0.0,
        risk_pct=0.0,
        rr_ratio=1.2,  # INVALID < 2.0
        sl_tp_valid=False,
        daily_drawdown_used_pct=0.25,
        daily_drawdown_remaining_pct=2.75,
        max_exposure_check_passed=True,
        summary="bad",
    )
    state["risk_plan"] = bad_plan.model_dump()
    res = evaluate_post_risk_veto(state, cfg)
    assert res.passed is False
    assert "RISK_LIMIT_VETO" in res.triggered_by
    assert len(res.reasons) >= 3
