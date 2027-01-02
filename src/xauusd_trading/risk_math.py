"""Deterministic quantitative calculations for XAU/USD risk, timing, and execution."""

from __future__ import annotations

import hashlib
from typing import Any

from xauusd_trading.config import Settings
from xauusd_trading.risk.fraction_math import (
    compute_rational_position_size,
    floor_fraction_to_step,
    to_fraction,
    validate_fraction_sl_tp,
)
from xauusd_trading.schemas import (
    AccountState,
    MacroEvent,
    RiskPlan,
    SpreadStatus,
    TradeAction,
    TradingSession,
    VolatilityRegime,
    parse_iso_utc,
)

HIGH_IMPACT_KEYWORDS = ("CPI", "NFP", "FOMC", "POWELL", "PCE", "NON-FARM", "PAYROLL", "RATE DECISION")


def classify_trading_session(timestamp_utc: str) -> TradingSession:
    """Classify UTC timestamp into XAU/USD institutional trading session."""
    dt = parse_iso_utc(timestamp_utc)
    hour = dt.hour
    if 0 <= hour < 7:
        return TradingSession.ASIAN
    if 7 <= hour < 12:
        return TradingSession.LONDON
    if 12 <= hour < 16:
        return TradingSession.OVERLAP
    if 16 <= hour < 21:
        return TradingSession.NY
    return TradingSession.ROLLOVER


def classify_spread_status(spread_pips: float, max_spread_pips: float) -> SpreadStatus:
    """Classify XAU/USD spread (1 pip = $0.10) against configured max threshold."""
    if spread_pips > max_spread_pips:
        return SpreadStatus.SPIKE
    if spread_pips <= 1.8:
        return SpreadStatus.TIGHT
    if spread_pips <= min(3.0, max_spread_pips * 0.86):
        return SpreadStatus.NORMAL
    return SpreadStatus.ELEVATED


def classify_volatility_regime(m15_atr: float, h1_atr: float, h4_atr: float) -> VolatilityRegime:
    """Classify XAU/USD ATR-14 volatility regime (in USD)."""
    # Typical Spot Gold benchmarks (approx): H1 ATR low < $6, normal $6–$18, extreme > $18
    if h1_atr >= 18.0 or m15_atr >= 9.0 or h4_atr >= 35.0:
        return VolatilityRegime.EXTREME
    if h1_atr <= 6.0 and m15_atr <= 3.0:
        return VolatilityRegime.LOW
    return VolatilityRegime.NORMAL


def evaluate_news_blackout(
    reference_time_utc: str,
    macro_events: list[MacroEvent],
    blackout_minutes: int,
) -> tuple[bool, list[str], int | None]:
    """Check high-impact USD/XAU economic events within +/- blackout_minutes.

    Returns:
        (blackout_active, active_catalyst_labels, nearest_event_abs_minutes)
    """
    ref_dt = parse_iso_utc(reference_time_utc)
    active: list[str] = []
    nearest: int | None = None

    for event in macro_events:
        if event.currency.upper() not in {"USD", "XAU", "ALL"}:
            continue
        title_upper = event.title.upper()
        is_high_impact = event.impact == "high" or any(kw in title_upper for kw in HIGH_IMPACT_KEYWORDS)
        if not is_high_impact:
            continue

        event_dt = parse_iso_utc(event.scheduled_time_utc)
        delta_minutes = abs((event_dt - ref_dt).total_seconds()) / 60.0
        delta_int = round(delta_minutes)
        if nearest is None or delta_int < nearest:
            nearest = delta_int

        if delta_minutes <= blackout_minutes:
            signed_min = round((event_dt - ref_dt).total_seconds() / 60.0)
            direction = f"in {signed_min}m" if signed_min >= 0 else f"{abs(signed_min)}m ago"
            active.append(f"{event.category}: {event.title} ({direction})")

    return (len(active) > 0, active, nearest)


def compute_data_age_seconds(timestamp_utc: str, reference_now_utc: str) -> float:
    """Return age of market snapshot in seconds (clamped at 0.0 minimum)."""
    snap_dt = parse_iso_utc(timestamp_utc)
    now_dt = parse_iso_utc(reference_now_utc)
    return max(0.0, round((now_dt - snap_dt).total_seconds(), 2))


def round_down_to_step(value: float, step: float) -> float:
    """Floor lot size strictly via exact Fraction division so we NEVER round risk up."""
    if value <= 0 or step <= 0:
        return 0.0
    floored = floor_fraction_to_step(to_fraction(value), to_fraction(step))
    return round(float(floored), 6)


def validate_sl_tp_geometry(
    action: TradeAction,
    entry: float | None,
    stop_loss: float | None,
    take_profit: float | None,
) -> tuple[bool, list[str]]:
    """Verify strict directional geometry using exact Fraction comparisons."""
    return validate_fraction_sl_tp(
        action,
        to_fraction(entry) if entry is not None else None,
        to_fraction(stop_loss) if stop_loss is not None else None,
        to_fraction(take_profit) if take_profit is not None else None,
    )


def compute_deterministic_risk_plan(
    *,
    action: TradeAction,
    entry_price: float | None,
    raw_stop_loss: float | None,
    take_profit: float | None,
    m15_atr_14: float,
    account: AccountState,
    settings: Settings,
    risk_multiplier: float = 1.0,
    structural_sl_anchor: float | None = None,
) -> RiskPlan:
    """Compute a hard-enforced RiskPlan using exact Fraction floor-only sizing and fail-closed NO_TRADE."""
    dd_used = round(account.daily_drawdown_pct, 4)
    dd_remaining = round(max(0.0, settings.max_daily_drawdown_pct - dd_used), 4)
    exposure_ok = account.open_xauusd_positions < settings.max_concurrent_positions
    rejection_reasons: list[str] = []
    clamped_mult = max(0.0, min(1.0, risk_multiplier))

    if action == TradeAction.HOLD:
        return RiskPlan(
            approved=False,
            action=TradeAction.HOLD,
            daily_drawdown_used_pct=dd_used,
            daily_drawdown_remaining_pct=dd_remaining,
            max_exposure_check_passed=exposure_ok,
            rejection_reasons=["Technical setup proposed HOLD; no trade allocated."],
            summary="HOLD — no risk allocation required.",
        )

    if dd_used >= settings.max_daily_drawdown_pct:
        rejection_reasons.append(
            f"Daily drawdown limit reached ({dd_used:.2f}% >= {settings.max_daily_drawdown_pct:.2f}%)."
        )

    if not exposure_ok:
        rejection_reasons.append(
            f"Max concurrent XAU/USD positions reached ({account.open_xauusd_positions} >= {settings.max_concurrent_positions})."
        )

    # Anchor base SL beyond nearest valid structural invalidation (Order Block / Sweep / Fib / S&R)
    base_sl = raw_stop_loss
    if structural_sl_anchor is not None and entry_price is not None:
        max_anchor_dist = max(4.0 * max(m15_atr_14, 1.0), 12.0)
        if action == TradeAction.BUY and structural_sl_anchor < entry_price:
            if (entry_price - structural_sl_anchor) <= max_anchor_dist:
                base_sl = min(raw_stop_loss, structural_sl_anchor) if raw_stop_loss is not None else structural_sl_anchor
        elif action == TradeAction.SELL and structural_sl_anchor > entry_price:
            if (structural_sl_anchor - entry_price) <= max_anchor_dist:
                base_sl = max(raw_stop_loss, structural_sl_anchor) if raw_stop_loss is not None else structural_sl_anchor

    # Apply ATR-14 SL buffer away from entry price so normal noise doesn't wick out stops
    atr_buffer = round(max(0.0, m15_atr_14) * settings.atr_sl_buffer_multiplier, 2)
    adjusted_sl = base_sl
    if base_sl is not None and entry_price is not None:
        if action == TradeAction.BUY:
            adjusted_sl = round(base_sl - atr_buffer, 2)
        elif action == TradeAction.SELL:
            adjusted_sl = round(base_sl + atr_buffer, 2)

    # Exact rational Fraction sizing (floor-only, fail-closed on missing/wrong-side SL or over-budget risk)
    capped_max_risk_pct = settings.max_risk_per_trade_pct * clamped_mult
    effective_risk_pct = min(capped_max_risk_pct, dd_remaining)
    sizing = compute_rational_position_size(
        action=action,
        entry_price=entry_price,
        stop_loss=adjusted_sl,
        take_profit=take_profit,
        equity_usd=account.equity_usd,
        effective_max_risk_pct=effective_risk_pct,
        min_risk_reward_ratio=settings.min_risk_reward_ratio,
        contract_size_oz=settings.contract_size_oz,
        lot_step=settings.lot_step,
        min_lot_size=settings.min_lot_size,
        max_lot_size=settings.max_lot_size,
    )
    if not sizing.sl_tp_valid:
        rejection_reasons.extend(sizing.reasons)
        return RiskPlan(
            approved=False,
            action=action,
            entry_price=entry_price if (entry_price and entry_price > 0) else None,
            stop_loss=adjusted_sl if (adjusted_sl and adjusted_sl > 0) else None,
            take_profit=take_profit if (take_profit and take_profit > 0) else None,
            atr_buffer_usd=atr_buffer,
            sl_tp_valid=False,
            daily_drawdown_used_pct=dd_used,
            daily_drawdown_remaining_pct=dd_remaining,
            max_exposure_check_passed=exposure_ok,
            rejection_reasons=rejection_reasons,
            summary=f"Rejected: {'; '.join(rejection_reasons)}",
        )

    rejection_reasons.extend(sizing.reasons)
    approved = len(rejection_reasons) == 0 and sizing.approved
    assert entry_price is not None and adjusted_sl is not None and take_profit is not None
    summary = (
        f"APPROVED {action.value} {sizing.lot_size:.2f} lots @ {entry_price:.2f} | "
        f"SL {adjusted_sl:.2f} (ATR buf ${atr_buffer:.2f}) | TP {take_profit:.2f} | "
        f"R:R 1:{sizing.rr_ratio:.2f} | Risk ${sizing.risk_amount_usd:.2f} ({sizing.risk_pct:.2f}%)"
        if approved
        else f"REJECTED: {'; '.join(rejection_reasons)}"
    )

    return RiskPlan(
        approved=approved,
        action=action,
        entry_price=round(entry_price, 2),
        stop_loss=adjusted_sl,
        take_profit=round(take_profit, 2),
        atr_buffer_usd=atr_buffer,
        lot_size=sizing.lot_size if approved else 0.0,
        risk_amount_usd=sizing.risk_amount_usd if approved else 0.0,
        risk_pct=sizing.risk_pct if approved else 0.0,
        rr_ratio=sizing.rr_ratio,
        sl_tp_valid=sizing.sl_tp_valid,
        daily_drawdown_used_pct=dd_used,
        daily_drawdown_remaining_pct=dd_remaining,
        max_exposure_check_passed=exposure_ok,
        rejection_reasons=rejection_reasons,
        summary=summary,
    )


def generate_idempotency_key(
    *,
    run_id: str,
    symbol: str,
    action: TradeAction,
    entry: float | None,
    stop_loss: float | None,
    take_profit: float | None,
    lot_size: float,
) -> str:
    """Create a deterministic idempotency key preventing duplicate broker orders on retries."""
    payload = f"{run_id}|{symbol}|{action.value}|{entry}|{stop_loss}|{take_profit}|{lot_size:.2f}"
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"xau-{digest}"


def build_risk_summary_dict(plan: RiskPlan, settings: Settings) -> dict[str, Any]:
    """Compact summary dictionary for audit log details."""
    return {
        "approved": plan.approved,
        "lot_size": plan.lot_size,
        "risk_pct": plan.risk_pct,
        "rr_ratio": plan.rr_ratio,
        "max_risk_pct": settings.max_risk_per_trade_pct,
        "daily_drawdown_remaining_pct": plan.daily_drawdown_remaining_pct,
    }
