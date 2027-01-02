"""Module C: Levels, Fibonacci Golden Pocket & Geometry Detectors (5 strategies)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from xauusd_trading.strategies.indicators import (
    atr_series,
    ema_series,
    find_swing_highs,
    find_swing_lows,
    linear_regression_line,
)
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    SignalDirection,
    StrategySignal,
)

_TF_FIB_MULT: dict[str, float] = {
    "M1": 0.45,
    "1m": 0.45,
    "M5": 0.72,
    "5m": 0.72,
    "M15": 0.95,
    "15m": 0.95,
    "H1": 1.0,
    "1h": 1.0,
    "H4": 1.05,
    "4h": 1.05,
    "D1": 1.05,
    "1d": 1.05,
}


def detect_fibonacci_retracement(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["A"],
    enabled: bool = True,
) -> StrategySignal:
    """0.382 / 0.5 / 0.618-0.65 Golden Pocket pullback with TF reliability multiplier."""
    if len(bars) < 16:
        return StrategySignal(
            name="fibonacci_retracement",
            category="LEVELS",
            tier="A",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Fibonacci retracement.",
            enabled=enabled,
            weight=weight,
        )

    tf = str((context or {}).get("timeframe", "M15"))
    tf_mult = _TF_FIB_MULT.get(tf, 0.9)
    atr = atr_series(bars, 14)[-1]
    last = bars[-1]
    lo_val = min(b.low for b in bars[-min(len(bars), 40) : -2])
    hi_val = max(b.high for b in bars[-min(len(bars), 40) : -2])
    lo_idx = min(range(len(bars) - min(len(bars), 40), len(bars) - 2), key=lambda i: bars[i].low)
    hi_idx = max(range(len(bars) - min(len(bars), 40), len(bars) - 2), key=lambda i: bars[i].high)
    leg = hi_val - lo_val
    if leg < 1.8 * atr:
        return StrategySignal(
            name="fibonacci_retracement",
            category="LEVELS",
            tier="A",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Swing leg too small (<1.8 ATR) for Fib pocket.",
            enabled=enabled,
            weight=weight,
        )

    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    levels: dict[str, float] = {}
    if lo_idx < hi_idx:
        f382 = round(hi_val - 0.382 * leg, 2)
        f500 = round(hi_val - 0.500 * leg, 2)
        f618 = round(hi_val - 0.618 * leg, 2)
        f650 = round(hi_val - 0.650 * leg, 2)
        levels = {"fib_382": f382, "fib_500": f500, "fib_618": f618, "fib_650": f650, "swing_high": round(hi_val, 2), "swing_low": round(lo_val, 2)}
        if f650 - 0.25 * atr <= last.low <= f618 + 0.25 * atr:
            direction, conf = "LONG", min(0.92, 0.82 * tf_mult)
            levels["sl_anchor"] = round(f650 - 0.35 * atr, 2)
            reason = f"Golden Pocket 0.618–0.65 [{f650:.2f}–{f618:.2f}] LONG pullback (tf={tf})."
        elif f618 <= last.close <= f382 + 0.15 * atr:
            direction, conf = "LONG", min(0.75, 0.64 * tf_mult)
            levels["sl_anchor"] = round(f650 - 0.35 * atr, 2)
            reason = f"Bullish Fib pullback zone [{f618:.2f}–{f382:.2f}] (tf={tf})."
        else:
            reason = f"Price outside bullish Fib pocket [{f650:.2f}–{f382:.2f}]."
    else:
        f382 = round(lo_val + 0.382 * leg, 2)
        f500 = round(lo_val + 0.500 * leg, 2)
        f618 = round(lo_val + 0.618 * leg, 2)
        f650 = round(lo_val + 0.650 * leg, 2)
        levels = {"fib_382": f382, "fib_500": f500, "fib_618": f618, "fib_650": f650, "swing_high": round(hi_val, 2), "swing_low": round(lo_val, 2)}
        if f618 - 0.25 * atr <= last.high <= f650 + 0.25 * atr:
            direction, conf = "SHORT", min(0.92, 0.82 * tf_mult)
            levels["sl_anchor"] = round(f650 + 0.35 * atr, 2)
            reason = f"Golden Pocket 0.618–0.65 [{f618:.2f}–{f650:.2f}] SHORT pullback (tf={tf})."
        elif f382 - 0.15 * atr <= last.close <= f618:
            direction, conf = "SHORT", min(0.75, 0.64 * tf_mult)
            levels["sl_anchor"] = round(f650 + 0.35 * atr, 2)
            reason = f"Bearish Fib pullback zone [{f382:.2f}–{f618:.2f}] (tf={tf})."
        else:
            reason = f"Price outside bearish Fib pocket [{f382:.2f}–{f650:.2f}]."

    return StrategySignal(
        name="fibonacci_retracement",
        category="LEVELS",
        tier="A",
        regime_fit="trending",
        direction=direction,
        confidence=round(conf, 2),
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_support_resistance(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Static horizontal S/R clusters (trap filter applied by registry if uncorroborated)."""
    _ = context
    if len(bars) < 16:
        return StrategySignal(
            name="support_resistance",
            category="LEVELS",
            tier="C",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for S/R clustering.",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    tol = 0.65 * atr
    last = bars[-1]
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl = find_swing_lows(bars[:-1], left=2, right=2)

    for _, lvl in reversed(sl):
        touches = [p for _, p in sl if abs(p - lvl) <= tol]
        if len(touches) >= 2:
            zone = round(sum(touches) / len(touches), 2)
            if abs(last.low - zone) <= tol and last.close > zone:
                return StrategySignal(
                    name="support_resistance",
                    category="LEVELS",
                    tier="C",
                    regime_fit="ranging",
                    direction="LONG",
                    confidence=round(min(0.75, 0.50 + 0.08 * len(touches)), 2),
                    key_levels={"support": zone, "touches": float(len(touches)), "sl_anchor": round(zone - 0.35 * atr, 2)},
                    reason=f"Support bounce at {zone:.2f} ({len(touches)} touches).",
                    enabled=enabled,
                    weight=weight,
                )

    for _, lvl in reversed(sh):
        touches = [p for _, p in sh if abs(p - lvl) <= tol]
        if len(touches) >= 2:
            zone = round(sum(touches) / len(touches), 2)
            if abs(last.high - zone) <= tol and last.close < zone:
                return StrategySignal(
                    name="support_resistance",
                    category="LEVELS",
                    tier="C",
                    regime_fit="ranging",
                    direction="SHORT",
                    confidence=round(min(0.75, 0.50 + 0.08 * len(touches)), 2),
                    key_levels={"resistance": zone, "touches": float(len(touches)), "sl_anchor": round(zone + 0.35 * atr, 2)},
                    reason=f"Resistance reject at {zone:.2f} ({len(touches)} touches).",
                    enabled=enabled,
                    weight=weight,
                )

    return StrategySignal(
        name="support_resistance",
        category="LEVELS",
        tier="C",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No active multi-touch S/R bounce.",
        enabled=enabled,
        weight=weight,
    )


def detect_dynamic_sr(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Dynamic EMA 9/20/50/200 touch & bounce filter."""
    _ = context
    if len(bars) < 20:
        return StrategySignal(
            name="dynamic_sr",
            category="LEVELS",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for EMA dynamic S/R.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    e9 = ema_series(closes, 9)[-1]
    e20 = ema_series(closes, 20)[-1]
    e50 = ema_series(closes, 50)[-1]
    e200 = ema_series(closes, 200)[-1]
    atr = atr_series(bars, 14)[-1]
    last = bars[-1]
    levels = {"ema_9": round(e9, 2), "ema_20": round(e20, 2), "ema_50": round(e50, 2), "ema_200": round(e200, 2)}

    if e9 > e20 > e50 and (last.low <= e20 + 0.25 * atr) and last.close > e20:
        return StrategySignal(
            name="dynamic_sr",
            category="LEVELS",
            tier="C",
            regime_fit="trending",
            direction="LONG",
            confidence=0.66,
            key_levels=levels,
            reason=f"Bullish EMA stack bounce off EMA-20 ({e20:.2f}).",
            enabled=enabled,
            weight=weight,
        )
    if e9 < e20 < e50 and (last.high >= e20 - 0.25 * atr) and last.close < e20:
        return StrategySignal(
            name="dynamic_sr",
            category="LEVELS",
            tier="C",
            regime_fit="trending",
            direction="SHORT",
            confidence=0.66,
            key_levels=levels,
            reason=f"Bearish EMA stack rejection off EMA-20 ({e20:.2f}).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="dynamic_sr",
        category="LEVELS",
        tier="C",
        regime_fit="trending",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason="No clean dynamic EMA touch & bounce.",
        enabled=enabled,
        weight=weight,
    )


def detect_trend_lines(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Rolling swing diagonal trendline slope & retest (higher confidence on HTF)."""
    tf = str((context or {}).get("timeframe", "M15"))
    htf_boost = 0.08 if tf in ("H1", "1h", "H4", "4h", "D1", "1d") else 0.0
    if len(bars) < 20:
        return StrategySignal(
            name="trend_lines",
            category="LEVELS",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for trendline slope.",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    sl = find_swing_lows(bars[:-1], left=2, right=2)
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    last = bars[-1]
    now_x = len(bars) - 1

    if len(sl) >= 2:
        line = linear_regression_line(sl[-3:])
        if line and line[0] > 0.01 * atr:
            proj = round(line[0] * now_x + line[1], 2)
            if abs(last.low - proj) <= 0.65 * atr and last.close > proj:
                return StrategySignal(
                    name="trend_lines",
                    category="LEVELS",
                    tier="C",
                    regime_fit="trending",
                    direction="LONG",
                    confidence=round(min(0.85, 0.60 + htf_boost), 2),
                    key_levels={"trendline_support": proj, "slope": round(line[0], 4)},
                    reason=f"Rising trendline support bounce @ {proj:.2f}.",
                    enabled=enabled,
                    weight=weight,
                )
    if len(sh) >= 2:
        line = linear_regression_line(sh[-3:])
        if line and line[0] < -0.01 * atr:
            proj = round(line[0] * now_x + line[1], 2)
            if abs(last.high - proj) <= 0.65 * atr and last.close < proj:
                return StrategySignal(
                    name="trend_lines",
                    category="LEVELS",
                    tier="C",
                    regime_fit="trending",
                    direction="SHORT",
                    confidence=round(min(0.85, 0.60 + htf_boost), 2),
                    key_levels={"trendline_resistance": proj, "slope": round(line[0], 4)},
                    reason=f"Falling trendline resistance reject @ {proj:.2f}.",
                    enabled=enabled,
                    weight=weight,
                )
    return StrategySignal(
        name="trend_lines",
        category="LEVELS",
        tier="C",
        regime_fit="trending",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No active diagonal trendline retest.",
        enabled=enabled,
        weight=weight,
    )


def detect_gann_angles(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """1x1, 2x1, and 1x2 ATR-scaled price-time Gann angle strength from recent anchor."""
    _ = context
    if len(bars) < 16:
        return StrategySignal(
            name="gann_angles",
            category="LEVELS",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Gann angles.",
            enabled=enabled,
            weight=weight,
        )
    window = bars[-min(len(bars), 30) :]
    atr = atr_series(bars, 14)[-1]
    scale = max(atr * 0.45, 0.1)
    lo_idx = min(range(len(window) - 1), key=lambda i: window[i].low)
    hi_idx = max(range(len(window) - 1), key=lambda i: window[i].high)
    last = window[-1]
    dt = max(1, len(window) - 1 - min(lo_idx, hi_idx))
    if lo_idx < hi_idx:
        anchor = window[lo_idx].low
        dt = max(1, len(window) - 1 - lo_idx)
        g1x1 = anchor + scale * dt
        g2x1 = anchor + 2.0 * scale * dt
        g1x2 = anchor + 0.5 * scale * dt
        direction: SignalDirection = "LONG" if last.close > g1x1 else ("SHORT" if last.close < g1x2 else "NEUTRAL")
        conf = 0.62 if last.close > g2x1 else (0.52 if direction != "NEUTRAL" else 0.0)
        reason = f"Gann fan from low {anchor:.2f}: 1x1={g1x1:.2f}, 2x1={g2x1:.2f}, 1x2={g1x2:.2f}."
    else:
        anchor = window[hi_idx].high
        dt = max(1, len(window) - 1 - hi_idx)
        g1x1 = anchor - scale * dt
        g2x1 = anchor - 2.0 * scale * dt
        g1x2 = anchor - 0.5 * scale * dt
        direction = "SHORT" if last.close < g1x1 else ("LONG" if last.close > g1x2 else "NEUTRAL")
        conf = 0.62 if last.close < g2x1 else (0.52 if direction != "NEUTRAL" else 0.0)
        reason = f"Gann fan from high {anchor:.2f}: 1x1={g1x1:.2f}, 2x1={g2x1:.2f}, 1x2={g1x2:.2f}."

    return StrategySignal(
        name="gann_angles",
        category="LEVELS",
        tier="C",
        regime_fit="trending",
        direction=direction,
        confidence=conf,
        key_levels={"gann_1x1": round(g1x1, 2), "gann_2x1": round(g2x1, 2), "gann_1x2": round(g1x2, 2)},
        reason=reason,
        enabled=enabled,
        weight=weight,
    )
