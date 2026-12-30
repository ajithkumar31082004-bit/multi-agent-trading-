"""Batch 3 Price-Action, Zone, Trendline & Liquidity-Sweep detectors (6 strategies).

Derived from the third batch of 10 uploaded strategy guides:
- `fvg_ifvg_retest` (Standard FVG continuation + Inverse FVG flip)
- `hh_hl_pullback` (HH/HL uptrend HL pullback & LH/LL downtrend LH pullback)
- `sr_level_rejection` (Multi-touch Support & Resistance rejection bounce)
- `supply_demand_zone` (Fresh base-departure Supply & Demand zone reaction)
- `trendline_bounce` (Dynamic rising support / falling resistance trendline bounce)
- `liquidity_sweep_reversal` (Equal-Highs / Equal-Lows / swing sweep + wick rejection)

All detectors are strictly causal (zero look-ahead) and ATR-normalized.
"""

from __future__ import annotations

from collections.abc import Sequence

from xauusd_trading.schemas import TradeAction
from xauusd_trading.strategies.indicators import (
    atr_series,
    ema_series,
    find_swing_highs,
    find_swing_lows,
    linear_regression_line,
)
from xauusd_trading.strategies.models import OHLCVBar, StrategySignal


def _hold(strategy_id: str, strategy_name: str, source_charts: list[str], notes: str = "") -> StrategySignal:
    return StrategySignal(
        strategy_id=strategy_id,
        strategy_name=strategy_name,
        source_charts=source_charts,
        action=TradeAction.HOLD,
        confidence=0.0,
        pattern_notes=notes,
    )


def _clamp_conf(val: float) -> float:
    return round(max(0.35, min(0.95, val)), 2)


def _finalize(
    *,
    strategy_id: str,
    strategy_name: str,
    source_charts: list[str],
    action: TradeAction,
    entry: float,
    stop_loss: float,
    take_profit: float,
    atr: float,
    min_rr: float,
    confidence: float,
    pattern_level: float | None,
    pattern_notes: str,
    metadata: dict[str, object] | None = None,
) -> StrategySignal:
    if action == TradeAction.BUY:
        risk = entry - stop_loss
        if risk <= 0.2 * atr:
            stop_loss = entry - max(0.8 * atr, entry * 0.002)
            risk = entry - stop_loss
        tp = max(take_profit, entry + risk * min_rr)
        rr = (tp - entry) / risk
    else:
        risk = stop_loss - entry
        if risk <= 0.2 * atr:
            stop_loss = entry + max(0.8 * atr, entry * 0.002)
            risk = stop_loss - entry
        tp = min(take_profit, entry - risk * min_rr)
        rr = (entry - tp) / risk

    if risk > 6.0 * atr:
        return _hold(strategy_id, strategy_name, source_charts, "Rejected: stop distance > 6 ATR.")

    return StrategySignal(
        strategy_id=strategy_id,
        strategy_name=strategy_name,
        source_charts=source_charts,
        action=action,
        confidence=_clamp_conf(confidence),
        entry_price=round(entry, 2),
        stop_loss=round(stop_loss, 2),
        take_profit=round(tp, 2),
        rr_ratio=round(rr, 2),
        pattern_level=round(pattern_level, 2) if pattern_level is not None else None,
        pattern_notes=pattern_notes,
        metadata=dict(metadata or {}),
    )


def _bullish_rejection(curr: OHLCVBar, prev: OHLCVBar, atr: float) -> bool:
    """Detect hammer/pin-bar, bullish engulfing, or strong bullish bounce close."""
    body = curr.close - curr.open
    lower_wick = min(curr.open, curr.close) - curr.low
    rng = max(curr.high - curr.low, 1e-6)
    pin = body >= 0.05 * atr and lower_wick >= max(0.35 * atr, 0.45 * rng)
    engulf = curr.close > curr.open and prev.close < prev.open and curr.close >= prev.open and curr.open <= prev.close
    strong = body >= 0.35 * atr and curr.close > prev.close
    return pin or engulf or strong


def _bearish_rejection(curr: OHLCVBar, prev: OHLCVBar, atr: float) -> bool:
    """Detect shooting-star/pin-bar, bearish engulfing, or strong bearish rejection close."""
    body = curr.open - curr.close
    upper_wick = curr.high - max(curr.open, curr.close)
    rng = max(curr.high - curr.low, 1e-6)
    pin = body >= 0.05 * atr and upper_wick >= max(0.35 * atr, 0.45 * rng)
    engulf = curr.close < curr.open and prev.close > prev.open and curr.close <= prev.open and curr.open >= prev.close
    strong = body >= 0.35 * atr and curr.close < prev.close
    return pin or engulf or strong


def detect_fvg_ifvg_retest(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Image 2: Standard FVG continuation & Inverse FVG (IFVG) retest."""
    sid = "fvg_ifvg_retest"
    sname = "FVG & Inverse FVG Retest"
    charts = ["b3_img2_fvg_complete_guide"]
    n = len(bars)
    if n < 28:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    closes = [b.close for b in bars]
    ema21 = ema_series(closes, 21)
    last = bars[-1]
    prev = bars[-2]
    start = max(2, n - 20)

    # Scan recent causal FVGs from newest to oldest
    for i in range(n - 3, start - 1, -1):
        c1 = bars[i - 2]
        c3 = bars[i]
        # 1) Standard Bullish FVG in uptrend
        if c3.low > c1.high + 0.15 * atr and ema21[-1] > ema21[-8]:
            low_z, high_z = c1.high, c3.low
            # Ensure zone wasn't decisively invalidated below
            invalidated = any(b.close < low_z - 0.3 * atr for b in bars[i + 1 : n - 1])
            if not invalidated and min(last.low, prev.low) <= high_z and last.close > high_z and _bullish_rejection(last, prev, atr):
                sl = min(last.low, prev.low, low_z) - 0.30 * atr
                tp = last.close + max(2.2 * atr, (last.close - sl) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.BUY,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.72,
                    pattern_level=high_z,
                    pattern_notes=f"Bullish FVG retest [{low_z:.2f}-{high_z:.2f}] with confirmation.",
                    metadata={"fvg_type": "standard_bullish"},
                )

        # 2) Standard Bearish FVG in downtrend
        if c3.high < c1.low - 0.15 * atr and ema21[-1] < ema21[-8]:
            low_z, high_z = c3.high, c1.low
            invalidated = any(b.close > high_z + 0.3 * atr for b in bars[i + 1 : n - 1])
            if not invalidated and max(last.high, prev.high) >= low_z and last.close < low_z and _bearish_rejection(last, prev, atr):
                sl = max(last.high, prev.high, high_z) + 0.30 * atr
                tp = last.close - max(2.2 * atr, (sl - last.close) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.SELL,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.72,
                    pattern_level=low_z,
                    pattern_notes=f"Bearish FVG retest [{low_z:.2f}-{high_z:.2f}] with confirmation.",
                    metadata={"fvg_type": "standard_bearish"},
                )

        # 3) Inverse FVG (Bearish FVG broken upward -> flips into bullish support)
        if c3.high < c1.low - 0.15 * atr:
            low_z, high_z = c3.high, c1.low
            mid_bars = bars[i + 1 : n - 1]
            flipped = any(b.close > high_z + 0.15 * atr for b in mid_bars)
            if flipped and min(last.low, prev.low) <= high_z + 0.1 * atr and last.low >= low_z - 0.25 * atr:
                if last.close > high_z and _bullish_rejection(last, prev, atr):
                    sl = min(last.low, prev.low, low_z) - 0.30 * atr
                    tp = last.close + max(2.4 * atr, (last.close - sl) * min_rr)
                    return _finalize(
                        strategy_id=sid,
                        strategy_name=sname,
                        source_charts=charts,
                        action=TradeAction.BUY,
                        entry=last.close,
                        stop_loss=sl,
                        take_profit=tp,
                        atr=atr,
                        min_rr=min_rr,
                        confidence=0.74,
                        pattern_level=high_z,
                        pattern_notes=f"Bullish Inverse FVG (IFVG) flip [{low_z:.2f}-{high_z:.2f}].",
                        metadata={"fvg_type": "inverse_bullish"},
                    )

        # 4) Inverse FVG (Bullish FVG broken downward -> flips into bearish resistance)
        if c3.low > c1.high + 0.15 * atr:
            low_z, high_z = c1.high, c3.low
            mid_bars = bars[i + 1 : n - 1]
            flipped = any(b.close < low_z - 0.15 * atr for b in mid_bars)
            if flipped and max(last.high, prev.high) >= low_z - 0.1 * atr and last.high <= high_z + 0.25 * atr:
                if last.close < low_z and _bearish_rejection(last, prev, atr):
                    sl = max(last.high, prev.high, high_z) + 0.30 * atr
                    tp = last.close - max(2.4 * atr, (sl - last.close) * min_rr)
                    return _finalize(
                        strategy_id=sid,
                        strategy_name=sname,
                        source_charts=charts,
                        action=TradeAction.SELL,
                        entry=last.close,
                        stop_loss=sl,
                        take_profit=tp,
                        atr=atr,
                        min_rr=min_rr,
                        confidence=0.74,
                        pattern_level=low_z,
                        pattern_notes=f"Bearish Inverse FVG (IFVG) flip [{low_z:.2f}-{high_z:.2f}].",
                        metadata={"fvg_type": "inverse_bearish"},
                    )

    return _hold(sid, sname, charts)


def detect_hh_hl_pullback(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Images 3 & 6: Pullback entry at Higher Low (HH/HL) or Lower High (LH/LL)."""
    sid = "hh_hl_pullback"
    sname = "HH/HL & LH/LL Structure Pullback"
    charts = ["b3_img3_day10_hh_hl", "b3_img6_day10_lh_ll"]
    n = len(bars)
    if n < 34:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    swing_h = find_swing_highs(bars[:-1], left=2, right=2)
    swing_l = find_swing_lows(bars[:-1], left=2, right=2)
    if len(swing_h) < 2 or len(swing_l) < 2:
        return _hold(sid, sname, charts)

    # Bullish HH + HL pullback (buy higher low near/above prior HL)
    if swing_h[-1][1] > swing_h[-2][1] and swing_l[-1][1] > swing_l[-2][1]:
        prev_hl = swing_l[-1][1]
        last_hh = swing_h[-1][1]
        pullback_zone_high = prev_hl + 0.50 * (last_hh - prev_hl)
        if prev_hl < min(last.low, prev.low) <= pullback_zone_high and _bullish_rejection(last, prev, atr):
            sl = min(last.low, prev.low) - 0.35 * atr
            tp = max(last_hh, last.close + (last.close - sl) * min_rr)
            return _finalize(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.BUY,
                entry=last.close,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=0.71,
                pattern_level=prev_hl,
                pattern_notes=f"Uptrend HH/HL pullback bounce above HL {prev_hl:.2f} -> target {last_hh:.2f}.",
                metadata={"structure": "HH_HL"},
            )

    # Bearish LH + LL pullback (sell lower high below prior LH)
    if swing_h[-1][1] < swing_h[-2][1] and swing_l[-1][1] < swing_l[-2][1]:
        prev_lh = swing_h[-1][1]
        last_ll = swing_l[-1][1]
        pullback_zone_low = prev_lh - 0.50 * (prev_lh - last_ll)
        if pullback_zone_low <= max(last.high, prev.high) < prev_lh and _bearish_rejection(last, prev, atr):
            sl = max(last.high, prev.high) + 0.35 * atr
            tp = min(last_ll, last.close - (sl - last.close) * min_rr)
            return _finalize(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.SELL,
                entry=last.close,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=0.71,
                pattern_level=prev_lh,
                pattern_notes=f"Downtrend LH/LL pullback reject below LH {prev_lh:.2f} -> target {last_ll:.2f}.",
                metadata={"structure": "LH_LL"},
            )

    return _hold(sid, sname, charts)


def detect_sr_level_rejection(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Image 4: Multi-touch horizontal Support/Resistance bounce with rejection candle."""
    sid = "sr_level_rejection"
    sname = "Support & Resistance Rejection"
    charts = ["b3_img4_day10_support_resistance"]
    n = len(bars)
    if n < 36:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    tol = 0.65 * atr
    lookback_bars = bars[max(0, n - 80) : n - 2]

    swing_l = find_swing_lows(lookback_bars, left=2, right=2)
    swing_h = find_swing_highs(lookback_bars, left=2, right=2)

    # Multi-touch support cluster (>= 2 touches)
    for idx_i, lvl_i in reversed(swing_l):
        touches = [lvl for _, lvl in swing_l if abs(lvl - lvl_i) <= tol]
        if len(touches) >= 2:
            zone = sum(touches) / len(touches)
            if abs(min(last.low, prev.low) - zone) <= tol and last.close > zone and _bullish_rejection(last, prev, atr):
                sl = min(last.low, prev.low, zone) - 0.35 * atr
                tp = last.close + max(2.4 * atr, (last.close - sl) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.BUY,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.68 + min(0.12, 0.04 * (len(touches) - 1)),
                    pattern_level=zone,
                    pattern_notes=f"Support bounce at {zone:.2f} ({len(touches)} prior touches).",
                    metadata={"touches": len(touches), "zone_type": "support", "pivot_idx": idx_i},
                )

    # Multi-touch resistance cluster (>= 2 touches)
    for idx_i, lvl_i in reversed(swing_h):
        touches = [lvl for _, lvl in swing_h if abs(lvl - lvl_i) <= tol]
        if len(touches) >= 2:
            zone = sum(touches) / len(touches)
            if abs(max(last.high, prev.high) - zone) <= tol and last.close < zone and _bearish_rejection(last, prev, atr):
                sl = max(last.high, prev.high, zone) + 0.35 * atr
                tp = last.close - max(2.4 * atr, (sl - last.close) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.SELL,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.68 + min(0.12, 0.04 * (len(touches) - 1)),
                    pattern_level=zone,
                    pattern_notes=f"Resistance reject at {zone:.2f} ({len(touches)} prior touches).",
                    metadata={"touches": len(touches), "zone_type": "resistance", "pivot_idx": idx_i},
                )

    return _hold(sid, sname, charts)


def detect_supply_demand_zone(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Image 5: Fresh base-departure Supply & Demand zone retest with rejection."""
    sid = "supply_demand_zone"
    sname = "Supply & Demand Fresh Zone"
    charts = ["b3_img5_day10_supply_demand"]
    n = len(bars)
    if n < 30:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    start = max(2, n - 45)

    for i in range(n - 5, start, -1):
        base = bars[i]
        base_range = base.high - base.low
        if base_range > 1.4 * atr:
            continue
        dep = bars[i + 1]
        dep_next = bars[i + 2]

        # Fresh Demand Zone: base followed by explosive bullish departure
        if (dep.close - base.high) >= 1.2 * atr or (dep_next.close - base.high) >= 1.9 * atr:
            dz_low, dz_high = base.low, base.high
            intervening = bars[i + 3 : n - 2]
            fresh = all(b.low > dz_high for b in intervening)
            broken = any(b.close < dz_low - 0.15 * atr for b in bars[i + 3 : n - 1])
            if fresh and not broken and min(last.low, prev.low) <= dz_high and last.close > dz_high:
                if _bullish_rejection(last, prev, atr):
                    sl = min(dz_low, last.low) - 0.30 * atr
                    tp = last.close + max(2.4 * atr, (last.close - sl) * min_rr)
                    return _finalize(
                        strategy_id=sid,
                        strategy_name=sname,
                        source_charts=charts,
                        action=TradeAction.BUY,
                        entry=last.close,
                        stop_loss=sl,
                        take_profit=tp,
                        atr=atr,
                        min_rr=min_rr,
                        confidence=0.73,
                        pattern_level=dz_high,
                        pattern_notes=f"Fresh Demand Zone bounce [{dz_low:.2f}-{dz_high:.2f}].",
                        metadata={"zone_type": "demand"},
                    )

        # Fresh Supply Zone: base followed by explosive bearish departure
        if (base.low - dep.close) >= 1.2 * atr or (base.low - dep_next.close) >= 1.9 * atr:
            sz_low, sz_high = base.low, base.high
            intervening = bars[i + 3 : n - 2]
            fresh = all(b.high < sz_low for b in intervening)
            broken = any(b.close > sz_high + 0.15 * atr for b in bars[i + 3 : n - 1])
            if fresh and not broken and max(last.high, prev.high) >= sz_low and last.close < sz_low:
                if _bearish_rejection(last, prev, atr):
                    sl = max(sz_high, last.high) + 0.30 * atr
                    tp = last.close - max(2.4 * atr, (sl - last.close) * min_rr)
                    return _finalize(
                        strategy_id=sid,
                        strategy_name=sname,
                        source_charts=charts,
                        action=TradeAction.SELL,
                        entry=last.close,
                        stop_loss=sl,
                        take_profit=tp,
                        atr=atr,
                        min_rr=min_rr,
                        confidence=0.73,
                        pattern_level=sz_low,
                        pattern_notes=f"Fresh Supply Zone reject [{sz_low:.2f}-{sz_high:.2f}].",
                        metadata={"zone_type": "supply"},
                    )

    return _hold(sid, sname, charts)


def detect_trendline_bounce(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Image 9: Dynamic rising support or falling resistance trendline bounce."""
    sid = "trendline_bounce"
    sname = "Dynamic Trendline Bounce"
    charts = ["b3_img9_day11_trendline"]
    n = len(bars)
    if n < 34:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    window_len = min(48, n - 1)
    offset = n - 1 - window_len
    window = bars[offset : n - 1]
    last = bars[-1]
    prev = bars[-2]

    swing_l = find_swing_lows(window, left=2, right=2)
    swing_h = find_swing_highs(window, left=2, right=2)

    # Rising support trendline (>= 2 higher lows)
    if len(swing_l) >= 2:
        pts = swing_l[-3:]
        line = linear_regression_line(pts)
        if line and line[0] > 0.01 * atr:
            slope, intercept = line
            proj = slope * window_len + intercept
            if abs(min(last.low, prev.low) - proj) <= 0.60 * atr and last.close > proj and _bullish_rejection(last, prev, atr):
                sl = min(last.low, prev.low, proj) - 0.35 * atr
                tp = last.close + max(2.2 * atr, (last.close - sl) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.BUY,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.69 + (0.07 if len(pts) >= 3 else 0.0),
                    pattern_level=proj,
                    pattern_notes=f"Rising trendline support bounce @ {proj:.2f} ({len(pts)} swings).",
                    metadata={"touches": len(pts), "direction": "long"},
                )

    # Falling resistance trendline (>= 2 lower highs)
    if len(swing_h) >= 2:
        pts = swing_h[-3:]
        line = linear_regression_line(pts)
        if line and line[0] < -0.01 * atr:
            slope, intercept = line
            proj = slope * window_len + intercept
            if abs(max(last.high, prev.high) - proj) <= 0.60 * atr and last.close < proj and _bearish_rejection(last, prev, atr):
                sl = max(last.high, prev.high, proj) + 0.35 * atr
                tp = last.close - max(2.2 * atr, (sl - last.close) * min_rr)
                return _finalize(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.SELL,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=0.69 + (0.07 if len(pts) >= 3 else 0.0),
                    pattern_level=proj,
                    pattern_notes=f"Falling trendline resistance reject @ {proj:.2f} ({len(pts)} swings).",
                    metadata={"touches": len(pts), "direction": "short"},
                )

    return _hold(sid, sname, charts)


def detect_liquidity_sweep_reversal(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 3 Images 1 & 10: Swing / EQL / EQH liquidity sweep + wick rejection reversal."""
    sid = "liquidity_sweep_reversal"
    sname = "Liquidity Sweep Reversal"
    charts = ["b3_img1_reversal_guide", "b3_img10_day11_liquidity_sweep"]
    n = len(bars)
    if n < 28:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    swing_l = find_swing_lows(bars[max(0, n - 50) : n - 2], left=2, right=2)
    swing_h = find_swing_highs(bars[max(0, n - 50) : n - 2], left=2, right=2)

    # Bullish sweep: sweeps below prior swing low / SSL, rejects strongly back above
    if swing_l:
        target_low = min(lvl for _, lvl in swing_l[-3:])
        swept = min(last.low, prev.low) < target_low - 0.10 * atr
        reclaimed = last.close > target_low + 0.05 * atr
        if swept and reclaimed and _bullish_rejection(last, prev, atr):
            sl = min(last.low, prev.low) - 0.25 * atr
            eql_bonus = len([lvl for _, lvl in swing_l if abs(lvl - target_low) <= 0.6 * atr]) >= 2
            tp = last.close + max(2.4 * atr, (last.close - sl) * min_rr)
            return _finalize(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.BUY,
                entry=last.close,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=0.71 + (0.09 if eql_bonus else 0.0),
                pattern_level=target_low,
                pattern_notes=f"SSL sweep below {target_low:.2f} reclaimed (EQL={eql_bonus}).",
                metadata={"eql_sweep": eql_bonus, "direction": "long"},
            )

    # Bearish sweep: sweeps above prior swing high / BSL, rejects strongly back below
    if swing_h:
        target_high = max(lvl for _, lvl in swing_h[-3:])
        swept = max(last.high, prev.high) > target_high + 0.10 * atr
        reclaimed = last.close < target_high - 0.05 * atr
        if swept and reclaimed and _bearish_rejection(last, prev, atr):
            sl = max(last.high, prev.high) + 0.25 * atr
            eqh_bonus = len([lvl for _, lvl in swing_h if abs(lvl - target_high) <= 0.6 * atr]) >= 2
            tp = last.close - max(2.4 * atr, (sl - last.close) * min_rr)
            return _finalize(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.SELL,
                entry=last.close,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=0.71 + (0.09 if eqh_bonus else 0.0),
                pattern_level=target_high,
                pattern_notes=f"BSL sweep above {target_high:.2f} rejected (EQH={eqh_bonus}).",
                metadata={"eqh_sweep": eqh_bonus, "direction": "short"},
            )

    return _hold(sid, sname, charts)


BATCH3_PA_STRATEGIES = {
    "fvg_ifvg_retest": detect_fvg_ifvg_retest,
    "hh_hl_pullback": detect_hh_hl_pullback,
    "sr_level_rejection": detect_sr_level_rejection,
    "supply_demand_zone": detect_supply_demand_zone,
    "trendline_bounce": detect_trendline_bounce,
    "liquidity_sweep_reversal": detect_liquidity_sweep_reversal,
}
