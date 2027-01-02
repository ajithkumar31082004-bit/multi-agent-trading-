"""Module B: Smart Money Concepts (SMC) & Liquidity Detectors (7 strategies)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from xauusd_trading.strategies.indicators import (
    atr_series,
    find_swing_highs,
    find_swing_lows,
    has_recent_bearish_fvg,
    has_recent_bullish_fvg,
)
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    SignalDirection,
    StrategySignal,
)


def detect_market_structure(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """HH/HL uptrend vs LH/LL downtrend classification."""
    _ = context
    sh = find_swing_highs(bars, left=2, right=2)
    sl = find_swing_lows(bars, left=2, right=2)
    if len(sh) < 2 or len(sl) < 2:
        return StrategySignal(
            name="market_structure",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient swing pivots for HH/HL vs LH/LL classification.",
            enabled=enabled,
            weight=weight,
        )

    hh = sh[-1][1] > sh[-2][1]
    hl = sl[-1][1] > sl[-2][1]
    lh = sh[-1][1] < sh[-2][1]
    ll = sl[-1][1] < sl[-2][1]
    levels = {
        "last_swing_high": round(sh[-1][1], 2),
        "prev_swing_high": round(sh[-2][1], 2),
        "last_swing_low": round(sl[-1][1], 2),
        "prev_swing_low": round(sl[-2][1], 2),
    }
    direction: SignalDirection
    if hh and hl:
        direction, conf, reason = "LONG", 0.78, "Bullish HH/HL market structure."
    elif lh and ll:
        direction, conf, reason = "SHORT", 0.78, "Bearish LH/LL market structure."
    else:
        direction, conf, reason = "NEUTRAL", 0.30, "Mixed/ranging swing structure."

    return StrategySignal(
        name="market_structure",
        category="SMC",
        tier="B",
        regime_fit="trending",
        direction=direction,
        confidence=conf,
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_break_of_structure(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """BOS trend-continuation break beyond prior swing peak/trough."""
    _ = context
    if len(bars) < 12:
        return StrategySignal(
            name="break_of_structure",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for BOS.",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    last = bars[-1]
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl = find_swing_lows(bars[:-1], left=2, right=2)
    levels: dict[str, float] = {}
    if sh:
        levels["prior_high"] = round(sh[-1][1], 2)
    if sl:
        levels["prior_low"] = round(sl[-1][1], 2)

    if sh and last.close > sh[-1][1] + 0.08 * atr:
        return StrategySignal(
            name="break_of_structure",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="LONG",
            confidence=0.76,
            key_levels={**levels, "sl_anchor": round((sl[-1][1] if sl else last.low) - 0.3 * atr, 2)},
            reason=f"Bullish BOS close above swing high {sh[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    if sl and last.close < sl[-1][1] - 0.08 * atr:
        return StrategySignal(
            name="break_of_structure",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="SHORT",
            confidence=0.76,
            key_levels={**levels, "sl_anchor": round((sh[-1][1] if sh else last.high) + 0.3 * atr, 2)},
            reason=f"Bearish BOS close below swing low {sl[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="break_of_structure",
        category="SMC",
        tier="B",
        regime_fit="trending",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason="No decisive BOS close on latest candle.",
        enabled=enabled,
        weight=weight,
    )


def detect_change_of_character(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """CHoCH structural reversal break against prevailing HH/HL or LH/LL trend."""
    _ = context
    if len(bars) < 18:
        return StrategySignal(
            name="change_of_character",
            category="SMC",
            tier="B",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for CHoCH.",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    last = bars[-1]
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl = find_swing_lows(bars[:-1], left=2, right=2)
    if len(sh) < 2 or len(sl) < 2:
        return StrategySignal(
            name="change_of_character",
            category="SMC",
            tier="B",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Not enough pivots to detect CHoCH.",
            enabled=enabled,
            weight=weight,
        )

    uptrend = sh[-1][1] > sh[-2][1] and sl[-1][1] > sl[-2][1]
    downtrend = sh[-1][1] < sh[-2][1] and sl[-1][1] < sl[-2][1]
    levels = {"last_hl_or_ll": round(sl[-1][1], 2), "last_hh_or_lh": round(sh[-1][1], 2)}

    if uptrend and last.close < sl[-1][1] - 0.1 * atr:
        return StrategySignal(
            name="change_of_character",
            category="SMC",
            tier="B",
            regime_fit="breakout",
            direction="SHORT",
            confidence=0.77,
            key_levels={**levels, "sl_anchor": round(sh[-1][1] + 0.3 * atr, 2)},
            reason=f"Bearish CHoCH: closed below last HL {sl[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    if downtrend and last.close > sh[-1][1] + 0.1 * atr:
        return StrategySignal(
            name="change_of_character",
            category="SMC",
            tier="B",
            regime_fit="breakout",
            direction="LONG",
            confidence=0.77,
            key_levels={**levels, "sl_anchor": round(sl[-1][1] - 0.3 * atr, 2)},
            reason=f"Bullish CHoCH: closed above last LH {sh[-1][1]:.2f}.",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="change_of_character",
        category="SMC",
        tier="B",
        regime_fit="breakout",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason="No CHoCH reversal break confirmed.",
        enabled=enabled,
        weight=weight,
    )


def detect_fair_value_gap(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """3-candle Fair Value Gap (FVG) imbalance zones acting as magnets/re-entry zones."""
    _ = context
    n = len(bars)
    if n < 6:
        return StrategySignal(
            name="fair_value_gap",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for FVG scan.",
            enabled=enabled,
            weight=weight,
        )
    bull_fvg = has_recent_bullish_fvg(bars, n, lookback=16)
    bear_fvg = has_recent_bearish_fvg(bars, n, lookback=16)
    last = bars[-1]
    atr = atr_series(bars, 14)[-1]

    if bull_fvg and (not bear_fvg or last.close >= (bull_fvg[0] + bull_fvg[1]) / 2.0):
        lo, hi = round(bull_fvg[0], 2), round(bull_fvg[1], 2)
        in_gap = lo - 0.2 * atr <= last.low <= hi + 0.25 * atr
        return StrategySignal(
            name="fair_value_gap",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="LONG",
            confidence=0.76 if in_gap else 0.56,
            key_levels={"fvg_low": lo, "fvg_high": hi, "sl_anchor": round(lo - 0.3 * atr, 2)},
            reason=f"Bullish FVG [{lo:.2f}–{hi:.2f}] ({'retesting' if in_gap else 'magnet active'}).",
            enabled=enabled,
            weight=weight,
        )
    if bear_fvg:
        lo, hi = round(bear_fvg[0], 2), round(bear_fvg[1], 2)
        in_gap = lo - 0.25 * atr <= last.high <= hi + 0.2 * atr
        return StrategySignal(
            name="fair_value_gap",
            category="SMC",
            tier="B",
            regime_fit="trending",
            direction="SHORT",
            confidence=0.76 if in_gap else 0.56,
            key_levels={"fvg_low": lo, "fvg_high": hi, "sl_anchor": round(hi + 0.3 * atr, 2)},
            reason=f"Bearish FVG [{lo:.2f}–{hi:.2f}] ({'retesting' if in_gap else 'magnet active'}).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="fair_value_gap",
        category="SMC",
        tier="B",
        regime_fit="trending",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No unfilled 3-candle FVG in recent lookback.",
        enabled=enabled,
        weight=weight,
    )


def detect_order_blocks(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Supply & Demand / Order Block origin zones preceding impulsive displacement."""
    _ = context
    n = len(bars)
    if n < 10:
        return StrategySignal(
            name="order_blocks",
            category="SMC",
            tier="B",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Order Blocks.",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    last = bars[-1]

    for i in range(n - 3, max(1, n - 26), -1):
        origin = bars[i]
        imp = bars[i + 1]
        if origin.close < origin.open and (imp.close - imp.open) >= 1.15 * atr:
            lo, hi = round(origin.low, 2), round(origin.high, 2)
            mitigated = any(b.close < lo - 0.15 * atr for b in bars[i + 2 : n - 1])
            if not mitigated:
                retest = lo - 0.2 * atr <= last.low <= hi + 0.3 * atr
                return StrategySignal(
                    name="order_blocks",
                    category="SMC",
                    tier="B",
                    regime_fit="ranging",
                    direction="LONG",
                    confidence=0.77 if retest else 0.58,
                    key_levels={"ob_low": lo, "ob_high": hi, "sl_anchor": round(lo - 0.3 * atr, 2)},
                    reason=f"Bullish Order Block [{lo:.2f}–{hi:.2f}] ({'retested' if retest else 'active demand'}).",
                    enabled=enabled,
                    weight=weight,
                )
        if origin.close > origin.open and (imp.open - imp.close) >= 1.15 * atr:
            lo, hi = round(origin.low, 2), round(origin.high, 2)
            mitigated = any(b.close > hi + 0.15 * atr for b in bars[i + 2 : n - 1])
            if not mitigated:
                retest = lo - 0.3 * atr <= last.high <= hi + 0.2 * atr
                return StrategySignal(
                    name="order_blocks",
                    category="SMC",
                    tier="B",
                    regime_fit="ranging",
                    direction="SHORT",
                    confidence=0.77 if retest else 0.58,
                    key_levels={"ob_low": lo, "ob_high": hi, "sl_anchor": round(hi + 0.3 * atr, 2)},
                    reason=f"Bearish Order Block [{lo:.2f}–{hi:.2f}] ({'retested' if retest else 'active supply'}).",
                    enabled=enabled,
                    weight=weight,
                )
    return StrategySignal(
        name="order_blocks",
        category="SMC",
        tier="B",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No unmitigated impulsive Order Block found.",
        enabled=enabled,
        weight=weight,
    )


def detect_liquidity_stop_hunt(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """BSL/SSL sweep + strong rejection wick (>= 60% of body) closing back inside swept level."""
    _ = context
    if len(bars) < 12:
        return StrategySignal(
            name="liquidity_stop_hunt",
            category="SMC",
            tier="B",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for liquidity stop-hunt scan.",
            enabled=enabled,
            weight=weight,
        )
    last = bars[-1]
    prior = bars[max(0, len(bars) - 24) : -1]
    bsl = round(max(b.high for b in prior), 2)
    ssl = round(min(b.low for b in prior), 2)
    body = max(abs(last.close - last.open), 1e-6)
    upper_wick = last.high - max(last.open, last.close)
    lower_wick = min(last.open, last.close) - last.low
    atr = atr_series(bars, 14)[-1]

    if last.low < ssl and last.close > ssl and lower_wick >= 0.60 * body:
        return StrategySignal(
            name="liquidity_stop_hunt",
            category="SMC",
            tier="B",
            regime_fit="ranging",
            direction="LONG",
            confidence=0.79,
            key_levels={"ssl": ssl, "sweep_low": round(last.low, 2), "sl_anchor": round(last.low - 0.25 * atr, 2)},
            reason=f"SSL stop-hunt below {ssl:.2f} with rejection wick ({lower_wick / body:.2f}x body).",
            enabled=enabled,
            weight=weight,
        )
    if last.high > bsl and last.close < bsl and upper_wick >= 0.60 * body:
        return StrategySignal(
            name="liquidity_stop_hunt",
            category="SMC",
            tier="B",
            regime_fit="ranging",
            direction="SHORT",
            confidence=0.79,
            key_levels={"bsl": bsl, "sweep_high": round(last.high, 2), "sl_anchor": round(last.high + 0.25 * atr, 2)},
            reason=f"BSL stop-hunt above {bsl:.2f} with rejection wick ({upper_wick / body:.2f}x body).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="liquidity_stop_hunt",
        category="SMC",
        tier="B",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={"bsl": bsl, "ssl": ssl},
        reason=f"No stop-hunt sweep outside [{ssl:.2f}–{bsl:.2f}].",
        enabled=enabled,
        weight=weight,
    )


def detect_qml_pattern(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Quasimodo (QML): H->L->HH->LL bearish / L->H->LL->HH bullish + left-shoulder retest."""
    _ = context
    if len(bars) < 22:
        return StrategySignal(
            name="qml_pattern",
            category="SMC",
            tier="B",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Quasimodo (QML).",
            enabled=enabled,
            weight=weight,
        )
    atr = atr_series(bars, 14)[-1]
    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl = find_swing_lows(bars[:-1], left=2, right=2)
    last = bars[-1]

    if len(sh) >= 2 and len(sl) >= 2:
        h1_i, h1 = sh[-2]
        h2_i, h2 = sh[-1]
        l1_i, l1 = sl[-2]
        l2_i, l2 = sl[-1]
        # Bearish QML: H1 -> L1 -> HH(H2) -> LL(L2) then retest near H1 (left shoulder)
        if h1_i < l1_i < h2_i < l2_i and h2 > h1 and l2 < l1:
            if abs(last.high - h1) <= 0.75 * atr and last.close < h1 + 0.1 * atr:
                return StrategySignal(
                    name="qml_pattern",
                    category="SMC",
                    tier="B",
                    regime_fit="breakout",
                    direction="SHORT",
                    confidence=0.77,
                    key_levels={"left_shoulder": round(h1, 2), "head": round(h2, 2), "sl_anchor": round(h2 + 0.25 * atr, 2)},
                    reason=f"Bearish QML left-shoulder retest near {h1:.2f} (head {h2:.2f}).",
                    enabled=enabled,
                    weight=weight,
                )
        # Bullish QML: L1 -> H1 -> LL(L2) -> HH(H2) then retest near L1 (left shoulder)
        if l1_i < h1_i < l2_i < h2_i and l2 < l1 and h2 > h1:
            if abs(last.low - l1) <= 0.75 * atr and last.close > l1 - 0.1 * atr:
                return StrategySignal(
                    name="qml_pattern",
                    category="SMC",
                    tier="B",
                    regime_fit="breakout",
                    direction="LONG",
                    confidence=0.77,
                    key_levels={"left_shoulder": round(l1, 2), "head": round(l2, 2), "sl_anchor": round(l2 - 0.25 * atr, 2)},
                    reason=f"Bullish QML left-shoulder retest near {l1:.2f} (head {l2:.2f}).",
                    enabled=enabled,
                    weight=weight,
                )
    return StrategySignal(
        name="qml_pattern",
        category="SMC",
        tier="B",
        regime_fit="breakout",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={},
        reason="No Quasimodo (QML) shoulder retest detected.",
        enabled=enabled,
        weight=weight,
    )
