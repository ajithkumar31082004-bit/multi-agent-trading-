"""Exact rational position sizing using Python's fractions.Fraction (floor-only, fail-closed).

Inspired by tradermonty/claude-trading-skills: eliminates IEEE-754 floating-point
rounding drift in risk-budget calculations and strictly fails closed (`NO_TRADE`)
whenever stops are missing, on the wrong side of entry, or exceed the risk budget.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict

from xauusd_trading.schemas import TradeAction


def to_fraction(value: int | float | str | Fraction) -> Fraction:
    """Convert a decimal number or Fraction into an exact rational without float drift."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value, 1)
    if isinstance(value, float):
        return Fraction(str(value))
    return Fraction(value.strip())


def floor_fraction_to_step(value: Fraction, step: Fraction) -> Fraction:
    """Strictly floor a non-negative rational value down to the nearest step multiple."""
    if value <= 0 or step <= 0:
        return Fraction(0, 1)
    units = value // step  # exact integer floor division
    return units * step


def validate_fraction_sl_tp(
    action: TradeAction,
    entry: Fraction | None,
    stop_loss: Fraction | None,
    take_profit: Fraction | None,
) -> tuple[bool, list[str]]:
    """Fail-closed directional geometry validator using exact rational comparisons."""
    reasons: list[str] = []
    if action == TradeAction.HOLD:
        return False, ["Action is HOLD; no directional order geometry."]
    if entry is None or entry <= 0:
        reasons.append("Missing or non-positive entry price.")
    if stop_loss is None or stop_loss <= 0:
        reasons.append("Missing or non-positive stop loss.")
    if take_profit is None or take_profit <= 0:
        reasons.append("Missing or non-positive take profit.")
    if reasons:
        return False, reasons

    assert entry is not None and stop_loss is not None and take_profit is not None
    if action == TradeAction.BUY:
        if stop_loss >= entry:
            reasons.append(
                f"Invalid BUY SL ({float(stop_loss):.2f}) >= entry ({float(entry):.2f})."
            )
        if take_profit <= entry:
            reasons.append(
                f"Invalid BUY TP ({float(take_profit):.2f}) <= entry ({float(entry):.2f})."
            )
    elif action == TradeAction.SELL:
        if stop_loss <= entry:
            reasons.append(
                f"Invalid SELL SL ({float(stop_loss):.2f}) <= entry ({float(entry):.2f})."
            )
        if take_profit >= entry:
            reasons.append(
                f"Invalid SELL TP ({float(take_profit):.2f}) >= entry ({float(entry):.2f})."
            )
    return (len(reasons) == 0, reasons)


class RationalRiskSizing(BaseModel):
    """Exact Fraction-backed sizing result with fail-closed NO_TRADE semantics."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["APPROVED", "NO_TRADE"]
    approved: bool
    sl_tp_valid: bool
    lot_size: float
    lot_size_fraction: str
    risk_amount_usd: float
    risk_pct: float
    risk_pct_fraction: str
    rr_ratio: float
    rr_ratio_fraction: str
    sl_distance: float
    tp_distance: float
    reasons: list[str] = []


def compute_rational_position_size(
    *,
    action: TradeAction,
    entry_price: int | float | str | Fraction | None,
    stop_loss: int | float | str | Fraction | None,
    take_profit: int | float | str | Fraction | None,
    equity_usd: int | float | str | Fraction,
    effective_max_risk_pct: int | float | str | Fraction,
    min_risk_reward_ratio: int | float | str | Fraction,
    contract_size_oz: int | float | str | Fraction = 100,
    lot_step: int | float | str | Fraction = "0.01",
    min_lot_size: int | float | str | Fraction = "0.01",
    max_lot_size: int | float | str | Fraction = "20.0",
) -> RationalRiskSizing:
    """Compute exact floor-only position size using Fraction; fail closed to NO_TRADE on any violation."""
    entry_f = to_fraction(entry_price) if entry_price is not None else None
    sl_f = to_fraction(stop_loss) if stop_loss is not None else None
    tp_f = to_fraction(take_profit) if take_profit is not None else None
    equity_f = to_fraction(equity_usd)
    max_risk_pct_f = to_fraction(effective_max_risk_pct)
    min_rr_f = to_fraction(min_risk_reward_ratio)
    contract_f = to_fraction(contract_size_oz)
    step_f = to_fraction(lot_step)
    min_lot_f = to_fraction(min_lot_size)
    max_lot_f = to_fraction(max_lot_size)

    def _fail(reasons: list[str], *, sl_tp_valid: bool = False, sl_dist: Fraction = Fraction(0), tp_dist: Fraction = Fraction(0), rr: Fraction = Fraction(0)) -> RationalRiskSizing:
        return RationalRiskSizing(
            outcome="NO_TRADE",
            approved=False,
            sl_tp_valid=sl_tp_valid,
            lot_size=0.0,
            lot_size_fraction="0/1",
            risk_amount_usd=0.0,
            risk_pct=0.0,
            risk_pct_fraction="0/1",
            rr_ratio=round(float(rr), 2),
            rr_ratio_fraction=f"{rr.numerator}/{rr.denominator}",
            sl_distance=round(float(sl_dist), 4),
            tp_distance=round(float(tp_dist), 4),
            reasons=reasons,
        )

    if equity_f <= 0:
        return _fail(["Account equity must be positive."])

    sl_tp_ok, geom_reasons = validate_fraction_sl_tp(action, entry_f, sl_f, tp_f)
    if not sl_tp_ok:
        return _fail(geom_reasons, sl_tp_valid=False)

    assert entry_f is not None and sl_f is not None and tp_f is not None
    sl_dist = abs(entry_f - sl_f)
    tp_dist = abs(tp_f - entry_f)
    if sl_dist <= 0:
        return _fail(["Stop-loss distance must be > 0."], sl_tp_valid=False)

    rr_f = tp_dist / sl_dist
    reasons: list[str] = []
    if rr_f < min_rr_f:
        reasons.append(
            f"R:R ratio {float(rr_f):.2f} below minimum {float(min_rr_f):.2f} (exact rational check)."
        )

    if max_risk_pct_f <= 0:
        reasons.append("Effective risk budget is <= 0%.")

    risk_per_lot_f = sl_dist * contract_f
    max_risk_usd_f = equity_f * max_risk_pct_f / Fraction(100, 1)

    if risk_per_lot_f <= 0 or max_risk_usd_f <= 0:
        lot_f = Fraction(0, 1)
    else:
        raw_lots_f = max_risk_usd_f / risk_per_lot_f
        capped_lots_f = min(raw_lots_f, max_lot_f)
        lot_f = floor_fraction_to_step(capped_lots_f, step_f)

    if lot_f < min_lot_f:
        lot_f = Fraction(0, 1)
        reasons.append(
            f"Calculated lot size below minimum tradable lot ({float(min_lot_f):.2f})."
        )

    actual_risk_usd_f = lot_f * risk_per_lot_f
    actual_risk_pct_f = (actual_risk_usd_f / equity_f) * Fraction(100, 1)

    # Hard exact check: actual risk MUST NOT exceed budget by even 1 rational unit
    if actual_risk_pct_f > max_risk_pct_f:
        reasons.append(
            f"Exact computed risk {float(actual_risk_pct_f):.4f}% exceeds max {float(max_risk_pct_f):.4f}%."
        )

    if reasons:
        return RationalRiskSizing(
            outcome="NO_TRADE",
            approved=False,
            sl_tp_valid=True,
            lot_size=0.0,
            lot_size_fraction="0/1",
            risk_amount_usd=0.0,
            risk_pct=0.0,
            risk_pct_fraction="0/1",
            rr_ratio=round(float(rr_f), 2),
            rr_ratio_fraction=f"{rr_f.numerator}/{rr_f.denominator}",
            sl_distance=round(float(sl_dist), 4),
            tp_distance=round(float(tp_dist), 4),
            reasons=reasons,
        )

    return RationalRiskSizing(
        outcome="APPROVED",
        approved=True,
        sl_tp_valid=True,
        lot_size=round(float(lot_f), 6),
        lot_size_fraction=f"{lot_f.numerator}/{lot_f.denominator}",
        risk_amount_usd=round(float(actual_risk_usd_f), 2),
        risk_pct=round(float(actual_risk_pct_f), 4),
        risk_pct_fraction=f"{actual_risk_pct_f.numerator}/{actual_risk_pct_f.denominator}",
        rr_ratio=round(float(rr_f), 2),
        rr_ratio_fraction=f"{rr_f.numerator}/{rr_f.denominator}",
        sl_distance=round(float(sl_dist), 4),
        tp_distance=round(float(tp_dist), 4),
        reasons=[],
    )
