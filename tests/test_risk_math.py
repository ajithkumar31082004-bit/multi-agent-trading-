"""Unit tests for deterministic risk math, news blackout, and session classification."""

from __future__ import annotations

from xauusd_trading.config import Settings
from xauusd_trading.risk_math import (
    classify_spread_status,
    classify_trading_session,
    compute_deterministic_risk_plan,
    evaluate_news_blackout,
    generate_idempotency_key,
    round_down_to_step,
)
from xauusd_trading.schemas import (
    AccountState,
    MacroEvent,
    SpreadStatus,
    TradeAction,
    TradingSession,
)


def test_classify_trading_sessions():
    assert classify_trading_session("2026-12-27T03:00:00Z") == TradingSession.ASIAN
    assert classify_trading_session("2026-12-27T09:00:00Z") == TradingSession.LONDON
    assert classify_trading_session("2026-12-27T13:30:00Z") == TradingSession.OVERLAP
    assert classify_trading_session("2026-12-27T18:00:00Z") == TradingSession.NY
    assert classify_trading_session("2026-12-27T22:15:00Z") == TradingSession.ROLLOVER


def test_classify_spread_status():
    assert classify_spread_status(1.5, 3.5) == SpreadStatus.TIGHT
    assert classify_spread_status(2.4, 3.5) == SpreadStatus.NORMAL
    assert classify_spread_status(3.4, 3.5) == SpreadStatus.ELEVATED
    assert classify_spread_status(4.0, 3.5) == SpreadStatus.SPIKE


def test_evaluate_news_blackout_window():
    events = [
        MacroEvent(
            event_id="1",
            title="US Core CPI",
            currency="USD",
            impact="high",
            scheduled_time_utc="2026-12-27T13:55:00Z",
            category="CPI",
        )
    ]
    active, catalysts, nearest = evaluate_news_blackout("2026-12-27T13:30:00Z", events, 30)
    assert active is True
    assert nearest == 25
    assert "CPI" in catalysts[0]

    active_far, _, _ = evaluate_news_blackout("2026-12-27T12:00:00Z", events, 30)
    assert active_far is False


def test_round_down_never_rounds_risk_up():
    assert round_down_to_step(0.1299, 0.01) == 0.12
    assert round_down_to_step(0.009, 0.01) == 0.0


def test_risk_plan_applies_atr_buffer_and_respects_1pct_cap():
    cfg = Settings(
        max_risk_per_trade_pct=1.0,
        min_risk_reward_ratio=2.0,
        atr_sl_buffer_multiplier=0.5,
        contract_size_oz=100.0,
    )
    acct = AccountState(equity_usd=100_000.0, balance_usd=100_000.0, daily_drawdown_pct=0.0)
    plan = compute_deterministic_risk_plan(
        action=TradeAction.BUY,
        entry_price=2680.0,
        raw_stop_loss=2674.0,
        take_profit=2700.0,
        m15_atr_14=4.0,  # buffer = $2.00 => SL = 2672.0 (dist $8.00), TP dist = $20.00 => R:R = 2.50
        account=acct,
        settings=cfg,
    )
    assert plan.approved is True
    assert plan.stop_loss == 2672.0
    assert plan.rr_ratio == 2.5
    assert plan.lot_size == 1.25  # $1000 / ($8 * 100) = 1.25 lots exactly
    assert plan.risk_pct <= 1.0


def test_risk_plan_rejects_when_drawdown_limit_reached():
    cfg = Settings(max_daily_drawdown_pct=3.0)
    acct = AccountState(equity_usd=100_000.0, balance_usd=100_000.0, daily_drawdown_pct=3.0)
    plan = compute_deterministic_risk_plan(
        action=TradeAction.BUY,
        entry_price=2680.0,
        raw_stop_loss=2674.0,
        take_profit=2700.0,
        m15_atr_14=2.0,
        account=acct,
        settings=cfg,
    )
    assert plan.approved is False
    assert plan.daily_drawdown_remaining_pct == 0.0
    assert plan.lot_size == 0.0


def test_idempotency_key_deterministic():
    k1 = generate_idempotency_key(
        run_id="r1", symbol="XAU/USD", action=TradeAction.BUY, entry=2680.0, stop_loss=2672.0, take_profit=2700.0, lot_size=1.25
    )
    k2 = generate_idempotency_key(
        run_id="r1", symbol="XAU/USD", action=TradeAction.BUY, entry=2680.0, stop_loss=2672.0, take_profit=2700.0, lot_size=1.25
    )
    k3 = generate_idempotency_key(
        run_id="r2", symbol="XAU/USD", action=TradeAction.BUY, entry=2680.0, stop_loss=2672.0, take_profit=2700.0, lot_size=1.25
    )
    assert k1 == k2
    assert k1 != k3
