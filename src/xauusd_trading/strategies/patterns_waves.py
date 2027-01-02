"""Module D: Chart Patterns, Candlesticks, Elliott Wave & Harmonics (5 strategies)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from xauusd_trading.strategies.detectors import (
    detect_bullish_pennant,
    detect_cup_and_handle,
    detect_inverse_head_and_shoulders,
    detect_symmetrical_triangle,
    detect_tight_range_breakout,
)
from xauusd_trading.strategies.indicators import (
    atr_series,
    avg_volume,
    find_swing_highs,
    find_swing_lows,
)
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    SignalDirection,
    StrategySignal,
)


def detect_candlestick_patterns(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Bullish/Bearish Engulfing, Hammer, Shooting Star, and Doji."""
    _ = context
    if len(bars) < 3:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for candlestick pattern.",
            enabled=enabled,
            weight=weight,
        )
    last = bars[-1]
    prev = bars[-2]
    rng = max(last.high - last.low, 1e-6)
    body = abs(last.close - last.open)
    upper_wick = last.high - max(last.open, last.close)
    lower_wick = min(last.open, last.close) - last.low

    bull_engulf = last.close > last.open and prev.close < prev.open and last.close >= prev.open and last.open <= prev.close
    bear_engulf = last.close < last.open and prev.close > prev.open and last.close <= prev.open and last.open >= prev.close
    hammer = lower_wick >= 2.0 * max(body, 1e-6) and upper_wick <= 0.25 * rng and last.close >= last.open
    shooting_star = upper_wick >= 2.0 * max(body, 1e-6) and lower_wick <= 0.25 * rng and last.close <= last.open
    doji = body <= 0.12 * rng

    levels = {"close": round(last.close, 2), "body_ratio": round(body / rng, 2)}
    if bull_engulf:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="LONG",
            confidence=0.72,
            key_levels={**levels, "sl_anchor": round(min(last.low, prev.low), 2)},
            reason="Bullish Engulfing trigger candle.",
            enabled=enabled,
            weight=weight,
        )
    if bear_engulf:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="SHORT",
            confidence=0.72,
            key_levels={**levels, "sl_anchor": round(max(last.high, prev.high), 2)},
            reason="Bearish Engulfing trigger candle.",
            enabled=enabled,
            weight=weight,
        )
    if hammer:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="LONG",
            confidence=0.66,
            key_levels={**levels, "sl_anchor": round(last.low, 2)},
            reason="Bullish Hammer rejection candle.",
            enabled=enabled,
            weight=weight,
        )
    if shooting_star:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="SHORT",
            confidence=0.66,
            key_levels={**levels, "sl_anchor": round(last.high, 2)},
            reason="Bearish Shooting Star rejection candle.",
            enabled=enabled,
            weight=weight,
        )
    if doji:
        return StrategySignal(
            name="candlestick_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="session",
            direction="NEUTRAL",
            confidence=0.35,
            key_levels=levels,
            reason="Doji indecision candle.",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="candlestick_patterns",
        category="PATTERNS",
        tier="C",
        regime_fit="session",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason="No high-conviction candlestick reversal trigger.",
        enabled=enabled,
        weight=weight,
    )


def detect_breakout_patterns(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Triangle, Wedge/Pennant, and Rectangle (Tight Range) breakouts w/ volume check."""
    _ = context
    if len(bars) < 24:
        return StrategySignal(
            name="breakout_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for triangle/wedge/rectangle breakouts.",
            enabled=enabled,
            weight=weight,
        )
    base_vol = avg_volume(bars, len(bars) - 1, window=20)
    vol_ratio = (bars[-1].volume / base_vol) if base_vol > 0 else 1.0
    sub_signals = [
        detect_symmetrical_triangle(bars),
        detect_bullish_pennant(bars),
        detect_tight_range_breakout(bars),
    ]
    for s in sub_signals:
        if s.action.value in ("BUY", "SELL"):
            direction: SignalDirection = "LONG" if s.action.value == "BUY" else "SHORT"
            vol_ok = vol_ratio >= 1.25
            conf = s.confidence if vol_ok else round(max(0.25, s.confidence * 0.65), 2)
            lvls = {"volume_ratio": round(vol_ratio, 2)}
            if s.pattern_level is not None:
                lvls["breakout_level"] = s.pattern_level
            if s.stop_loss is not None:
                lvls["sl_anchor"] = s.stop_loss
            return StrategySignal(
                name="breakout_patterns",
                category="PATTERNS",
                tier="C",
                regime_fit="breakout",
                direction=direction,
                confidence=round(conf, 2),
                key_levels=lvls,
                reason=f"{s.strategy_name} (vol={vol_ratio:.2f}x{'' if vol_ok else ', unconfirmed'}): {s.pattern_notes}",
                enabled=enabled,
                weight=weight,
            )
    return StrategySignal(
        name="breakout_patterns",
        category="PATTERNS",
        tier="C",
        regime_fit="breakout",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={"volume_ratio": round(vol_ratio, 2)},
        reason="No Triangle, Wedge/Pennant, or Rectangle breakout active.",
        enabled=enabled,
        weight=weight,
    )


def detect_reversal_patterns(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Double/Triple Top & Bottom, Head & Shoulders, and Cup & Handle."""
    _ = context
    if len(bars) < 28:
        return StrategySignal(
            name="reversal_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for reversal chart patterns.",
            enabled=enabled,
            weight=weight,
        )
    for s in (detect_cup_and_handle(bars), detect_inverse_head_and_shoulders(bars)):
        if s.action.value in ("BUY", "SELL"):
            direction: SignalDirection = "LONG" if s.action.value == "BUY" else "SHORT"
            return StrategySignal(
                name="reversal_patterns",
                category="PATTERNS",
                tier="C",
                regime_fit="ranging",
                direction=direction,
                confidence=round(s.confidence, 2),
                key_levels={"neckline": s.pattern_level or 0.0, "sl_anchor": s.stop_loss or 0.0},
                reason=f"{s.strategy_name}: {s.pattern_notes}",
                enabled=enabled,
                weight=weight,
            )

    # Double/Triple Top & Bottom check
    atr = atr_series(bars, 14)[-1]
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl = find_swing_lows(bars[:-1], left=2, right=2)
    last = bars[-1]
    if len(sl) >= 2 and abs(sl[-1][1] - sl[-2][1]) <= 0.75 * atr and last.close > last.open:
        touches = len([p for _, p in sl[-4:] if abs(p - sl[-1][1]) <= 0.75 * atr])
        kind = "Triple Bottom" if touches >= 3 else "Double Bottom"
        return StrategySignal(
            name="reversal_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="ranging",
            direction="LONG",
            confidence=0.70 if touches >= 3 else 0.62,
            key_levels={"pattern_low": round(min(sl[-1][1], sl[-2][1]), 2), "touches": float(touches)},
            reason=f"{kind} reversal support near {sl[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    if len(sh) >= 2 and abs(sh[-1][1] - sh[-2][1]) <= 0.75 * atr and last.close < last.open:
        touches = len([p for _, p in sh[-4:] if abs(p - sh[-1][1]) <= 0.75 * atr])
        kind = "Triple Top" if touches >= 3 else "Double Top"
        return StrategySignal(
            name="reversal_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="ranging",
            direction="SHORT",
            confidence=0.70 if touches >= 3 else 0.62,
            key_levels={"pattern_high": round(max(sh[-1][1], sh[-2][1]), 2), "touches": float(touches)},
            reason=f"{kind} reversal resistance near {sh[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="reversal_patterns",
        category="PATTERNS",
        tier="C",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No Double/Triple Top/Bottom, H&S, or Cup & Handle breakout.",
        enabled=enabled,
        weight=weight,
    )


def detect_elliott_wave(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """5-wave impulse check validating Wave 2 (0.618) and Wave 4 (0.382) retracements."""
    _ = context
    sh = find_swing_highs(bars, left=2, right=2)
    sl = find_swing_lows(bars, left=2, right=2)
    if len(sh) < 2 or len(sl) < 3:
        return StrategySignal(
            name="elliott_wave",
            category="PATTERNS",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient pivots for Elliott 5-wave check.",
            enabled=enabled,
            weight=weight,
        )
    # Bullish Wave 2 / Wave 4 structural check: W2 >= 0.382..0.786 retrace of W1, W4 does not overlap W1
    w0 = sl[-3][1]
    w1 = sh[-2][1]
    w2 = sl[-2][1]
    w3 = sh[-1][1]
    w4 = sl[-1][1]
    if w1 > w0 and w3 > w1 and w2 > w0:
        w1_len = w1 - w0
        w2_ret = (w1 - w2) / max(w1_len, 1e-6)
        w3_len = w3 - w2
        w4_ret = (w3 - w4) / max(w3_len, 1e-6)
        if 0.38 <= w2_ret <= 0.78 and 0.23 <= w4_ret <= 0.55 and w4 > w1:
            return StrategySignal(
                name="elliott_wave",
                category="PATTERNS",
                tier="C",
                regime_fit="trending",
                direction="LONG",
                confidence=0.64,
                key_levels={"w1": round(w1, 2), "w2": round(w2, 2), "w3": round(w3, 2), "w4": round(w4, 2), "w2_ret": round(w2_ret, 2), "w4_ret": round(w4_ret, 2)},
                reason=f"Bullish Elliott Wave 5 setup: W2={w2_ret:.2f}, W4={w4_ret:.2f} (no W1 overlap).",
                enabled=enabled,
                weight=weight,
            )
    # Bearish mirror check
    if len(sh) >= 3 and len(sl) >= 2:
        bw0 = sh[-3][1]
        bw1 = sl[-2][1]
        bw2 = sh[-2][1]
        bw3 = sl[-1][1]
        bw4 = sh[-1][1]
        if bw1 < bw0 and bw3 < bw1 and bw2 < bw0:
            bw1_len = bw0 - bw1
            bw2_ret = (bw2 - bw1) / max(bw1_len, 1e-6)
            bw3_len = bw2 - bw3
            bw4_ret = (bw4 - bw3) / max(bw3_len, 1e-6)
            if 0.38 <= bw2_ret <= 0.78 and 0.23 <= bw4_ret <= 0.55 and bw4 < bw1:
                return StrategySignal(
                    name="elliott_wave",
                    category="PATTERNS",
                    tier="C",
                    regime_fit="trending",
                    direction="SHORT",
                    confidence=0.64,
                    key_levels={"w1": round(bw1, 2), "w2": round(bw2, 2), "w3": round(bw3, 2), "w4": round(bw4, 2), "w2_ret": round(bw2_ret, 2), "w4_ret": round(bw4_ret, 2)},
                    reason=f"Bearish Elliott Wave 5 setup: W2={bw2_ret:.2f}, W4={bw4_ret:.2f}.",
                    enabled=enabled,
                    weight=weight,
                )
    return StrategySignal(
        name="elliott_wave",
        category="PATTERNS",
        tier="C",
        regime_fit="trending",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No valid Elliott Wave 2 (0.618) / Wave 4 (0.382) impulse count.",
        enabled=enabled,
        weight=weight,
    )


def detect_harmonic_patterns(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """XABCD Fibonacci-ratio validator for Bat, Butterfly, and Crab patterns."""
    _ = context
    sh = find_swing_highs(bars, left=2, right=2)
    sl = find_swing_lows(bars, left=2, right=2)
    pivots = sorted([(i, p, "H") for i, p in sh] + [(i, p, "L") for i, p in sl], key=lambda x: x[0])
    if len(pivots) < 5:
        return StrategySignal(
            name="harmonic_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Need >=5 alternating swing pivots for XABCD harmonics.",
            enabled=enabled,
            weight=weight,
        )
    x_p, a_p, b_p, c_p, d_p = [p[1] for p in pivots[-5:]]
    xa = abs(a_p - x_p)
    ab = abs(b_p - a_p)
    if xa < 1e-6 or ab < 1e-6:
        return StrategySignal(
            name="harmonic_patterns",
            category="PATTERNS",
            tier="C",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Degenerate XABCD pivot leg.",
            enabled=enabled,
            weight=weight,
        )
    ab_xa = ab / xa
    ad_xa = abs(d_p - a_p) / xa
    pattern_name: str | None = None
    if 0.35 <= ab_xa <= 0.55 and 0.80 <= ad_xa <= 0.96:
        pattern_name = "Bat"
    elif 0.72 <= ab_xa <= 0.84 and 1.20 <= ad_xa <= 1.35:
        pattern_name = "Butterfly"
    elif 0.35 <= ab_xa <= 0.65 and 1.52 <= ad_xa <= 1.72:
        pattern_name = "Crab"

    if pattern_name is not None:
        direction: SignalDirection = "LONG" if d_p < c_p and a_p > x_p else ("SHORT" if d_p > c_p and a_p < x_p else "NEUTRAL")
        if direction != "NEUTRAL":
            return StrategySignal(
                name="harmonic_patterns",
                category="PATTERNS",
                tier="C",
                regime_fit="ranging",
                direction=direction,
                confidence=0.66,
                key_levels={"X": round(x_p, 2), "A": round(a_p, 2), "B": round(b_p, 2), "C": round(c_p, 2), "D": round(d_p, 2), "ab_xa": round(ab_xa, 2), "ad_xa": round(ad_xa, 2)},
                reason=f"{direction} Harmonic {pattern_name} PRZ at D={d_p:.2f} (AB/XA={ab_xa:.2f}, AD/XA={ad_xa:.2f}).",
                enabled=enabled,
                weight=weight,
            )
    return StrategySignal(
        name="harmonic_patterns",
        category="PATTERNS",
        tier="C",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={"ab_xa": round(ab_xa, 2), "ad_xa": round(ad_xa, 2)},
        reason=f"XABCD ratios outside Bat/Butterfly/Crab tolerances (AB/XA={ab_xa:.2f}).",
        enabled=enabled,
        weight=weight,
    )
