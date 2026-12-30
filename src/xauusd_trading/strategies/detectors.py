"""7 scale-invariant price-action & SMC strategy detectors derived from uploaded charts.

All detectors are strictly causal: when given `bars`, they inspect only history up to
`bars[-1]` with zero look-ahead bias and normalize thresholds by ATR-14 or % so they
apply cleanly across XAU/USD timeframes (M15/H1/H4/D1) and Gold futures (`GC=F`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from xauusd_trading.schemas import TradeAction
from xauusd_trading.strategies.indicators import (
    atr_series,
    avg_volume,
    ema_series,
    find_swing_highs,
    find_swing_lows,
    has_recent_bearish_fvg,
    has_recent_bullish_fvg,
    linear_regression_line,
)
from xauusd_trading.strategies.models import OHLCVBar, StrategySignal

StrategyFn = Callable[..., StrategySignal]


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


def _finalize_signal(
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
        min_tp = entry + risk * min_rr
        tp = max(take_profit, min_tp)
        rr = (tp - entry) / risk
    else:
        risk = stop_loss - entry
        if risk <= 0.2 * atr:
            stop_loss = entry + max(0.8 * atr, entry * 0.002)
            risk = stop_loss - entry
        min_tp = entry - risk * min_rr
        tp = min(take_profit, min_tp)
        rr = (entry - tp) / risk

    # Cap absurd stop distances (> 6 ATR) to keep risk math clean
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


def detect_cup_and_handle(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Images 1, 3, 8: Cup & Handle resistance breakout with shallow upper-half handle."""
    sid = "cup_and_handle"
    sname = "Cup & Handle Breakout"
    charts = ["img1_manipal_cup_handle", "img3_sansera_cup_handle", "img8_ksh_cup_handle"]
    n = len(bars)
    if n < 32:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    start_idx = max(0, n - 75)
    left_region_end = n - 14
    if left_region_end <= start_idx + 2:
        return _hold(sid, sname, charts)

    left_idx = max(range(start_idx, left_region_end), key=lambda i: bars[i].high)
    left_rim = bars[left_idx].high

    cup_slice_start = left_idx + 3
    cup_slice_end = n - 6
    if cup_slice_end <= cup_slice_start:
        return _hold(sid, sname, charts)

    cup_low_idx = min(range(cup_slice_start, cup_slice_end), key=lambda i: bars[i].low)
    cup_low = bars[cup_low_idx].low
    cup_depth = left_rim - cup_low
    if cup_depth < 2.2 * atr or (cup_depth / left_rim) > 0.30:
        return _hold(sid, sname, charts)

    right_rim_start = cup_low_idx + 3
    right_rim_end = n - 3
    if right_rim_end <= right_rim_start:
        return _hold(sid, sname, charts)

    right_rim_idx = max(range(right_rim_start, right_rim_end), key=lambda i: bars[i].high)
    right_rim = bars[right_rim_idx].high
    if abs(right_rim - left_rim) > max(1.8 * atr, cup_depth * 0.45):
        return _hold(sid, sname, charts)

    handle_bars = bars[right_rim_idx + 1 : n - 1]
    if len(handle_bars) < 2:
        return _hold(sid, sname, charts)

    handle_low = min(b.low for b in handle_bars)
    handle_depth = right_rim - handle_low
    if handle_low < (cup_low + 0.45 * cup_depth) or handle_depth > 0.55 * cup_depth:
        return _hold(sid, sname, charts)

    resistance = max(left_rim, right_rim)
    if not (last.close > resistance - 0.1 * atr and prev.close <= resistance + 0.05 * atr and last.close > prev.close):
        return _hold(sid, sname, charts)

    vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
    conf = 0.66 + (0.12 if vol_ratio >= 1.15 else 0.0) + (0.08 if handle_depth <= 0.35 * cup_depth else 0.0)
    entry = last.close
    sl = min(handle_low, last.low) - 0.35 * atr
    tp = resistance + 0.85 * cup_depth

    return _finalize_signal(
        strategy_id=sid,
        strategy_name=sname,
        source_charts=charts,
        action=TradeAction.BUY,
        entry=entry,
        stop_loss=sl,
        take_profit=tp,
        atr=atr,
        min_rr=min_rr,
        confidence=conf,
        pattern_level=resistance,
        pattern_notes=f"Cup&Handle BO above {resistance:.2f} (depth={cup_depth:.2f}, handle_low={handle_low:.2f}).",
        metadata={"cup_depth": round(cup_depth, 2), "vol_ratio": round(vol_ratio, 2)},
    )


def detect_tight_range_breakout(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Images 2, 4, 9: Tight horizontal consolidation box after impulse -> breakout."""
    sid = "tight_range_breakout"
    sname = "Tight Range Breakout"
    charts = ["img2_piramal_tight_range", "img4_navin_tight_range", "img9_diffusion_tight_range"]
    n = len(bars)
    if n < 24:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    closes = [b.close for b in bars]
    ema21 = ema_series(closes, 21)

    for box_len in (6, 8, 10):
        box_start = n - 1 - box_len
        if box_start < 12:
            continue
        box = bars[box_start : n - 1]
        box_high = max(b.high for b in box)
        box_low = min(b.low for b in box)
        box_height = box_high - box_low
        if box_height <= 0.1 * atr or box_height > 2.6 * atr:
            continue

        impulse = bars[max(0, box_start - 16) : box_start]
        impulse_low = min(b.low for b in impulse)
        impulse_gain = box_high - impulse_low
        impulse_net = impulse[-1].close - impulse[0].open
        if impulse_gain < 2.2 * atr or impulse_net <= 0.8 * atr:
            continue
        if box_height > 0.55 * impulse_gain:
            continue
        if ((box_high + box_low) / 2.0) < ema21[n - 2]:
            continue

        if last.close > box_high + 0.05 * atr and prev.close <= box_high + 0.05 * atr:
            vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
            tightness_bonus = 0.10 if box_height <= 1.8 * atr else 0.0
            conf = 0.65 + tightness_bonus + (0.10 if vol_ratio >= 1.15 else 0.0)
            entry = last.close
            sl = box_low - 0.30 * atr
            tp = entry + 0.75 * impulse_gain
            return _finalize_signal(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.BUY,
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=conf,
                pattern_level=box_high,
                pattern_notes=f"Tight range ({box_len}b, h={box_height:.2f}) BO above {box_high:.2f}.",
                metadata={"box_bars": box_len, "box_height_atr": round(box_height / atr, 2)},
            )

    return _hold(sid, sname, charts)


def detect_breakout_retest(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Images 2, 5 base: Horizontal resistance break followed by support retest bounce."""
    sid = "breakout_retest"
    sname = "Resistance Breakout & Retest"
    charts = ["img2_piramal_retest", "img5_alicon_retest"]
    n = len(bars)
    if n < 26:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    swings = find_swing_highs(bars[:-4], left=2, right=2)
    recent_swings = [(idx, lvl) for idx, lvl in swings if n - 35 <= idx <= n - 6]
    if not recent_swings:
        return _hold(sid, sname, charts)

    for res_idx, res_level in reversed(recent_swings):
        post_break = bars[res_idx + 2 : n - 2]
        if len(post_break) < 2:
            continue
        broke_out = any(b.close > res_level + 0.25 * atr for b in post_break)
        if not broke_out:
            continue

        retest_window = bars[n - 4 : n - 1]
        retest_low = min(b.low for b in retest_window)
        touched_zone = (res_level - 0.65 * atr) <= retest_low <= (res_level + 0.55 * atr)
        held_support = all(b.close >= res_level - 0.35 * atr for b in retest_window)
        if not (touched_zone and held_support):
            continue

        if last.close > res_level + 0.08 * atr and last.close > prev.close:
            vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
            conf = 0.67 + (0.08 if last.close > prev.high else 0.0) + (0.08 if vol_ratio >= 1.1 else 0.0)
            entry = last.close
            sl = min(retest_low, last.low) - 0.35 * atr
            tp = entry + max(2.4 * atr, (entry - sl) * min_rr)
            return _finalize_signal(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.BUY,
                entry=entry,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=conf,
                pattern_level=res_level,
                pattern_notes=f"Breakout-retest confirmed off former resistance {res_level:.2f}.",
                metadata={"retest_low": round(retest_low, 2), "vol_ratio": round(vol_ratio, 2)},
            )

    return _hold(sid, sname, charts)


def detect_bullish_pennant(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Image 5: Strong flagpole rally + converging pennant triangle -> upside breakout."""
    sid = "bullish_pennant"
    sname = "Bullish Pennant Breakout"
    charts = ["img5_alicon_bullish_pennant"]
    n = len(bars)
    if n < 28:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    for coil_len in (10, 14):
        coil_start = n - 1 - coil_len
        pole_start = coil_start - 10
        if pole_start < 0:
            continue
        pole = bars[pole_start:coil_start]
        coil = bars[coil_start : n - 1]
        pole_low = min(b.low for b in pole)
        pole_high = max(b.high for b in pole)
        pole_gain = pole_high - pole_low
        if pole_gain < 2.8 * atr or (pole[-1].close - pole[0].open) < 1.6 * atr:
            continue

        highs = [(i, b.high) for i, b in enumerate(coil)]
        lows = [(i, b.low) for i, b in enumerate(coil)]
        upper = linear_regression_line(highs)
        lower = linear_regression_line(lows)
        if not upper or not lower:
            continue
        u_slope, u_int = upper
        l_slope, l_int = lower
        if not (u_slope < 0 and l_slope > 0):
            continue

        left_width = u_int - l_int
        right_width = (u_slope * (coil_len - 1) + u_int) - (l_slope * (coil_len - 1) + l_int)
        if left_width <= 0 or right_width <= 0 or right_width >= left_width * 0.85:
            continue
        if left_width > 0.65 * pole_gain:
            continue

        upper_now = u_slope * coil_len + u_int
        upper_prev = u_slope * (coil_len - 1) + u_int
        if last.close > upper_now and prev.close <= upper_prev + 0.08 * atr:
            vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
            conf = 0.68 + (0.10 if vol_ratio >= 1.15 else 0.0)
            sl = min(b.low for b in coil[-4:]) - 0.30 * atr
            tp = last.close + 0.65 * pole_gain
            return _finalize_signal(
                strategy_id=sid,
                strategy_name=sname,
                source_charts=charts,
                action=TradeAction.BUY,
                entry=last.close,
                stop_loss=sl,
                take_profit=tp,
                atr=atr,
                min_rr=min_rr,
                confidence=conf,
                pattern_level=upper_now,
                pattern_notes=f"Bullish pennant ({coil_len}b) BO above {upper_now:.2f} (pole={pole_gain:.2f}).",
                metadata={"pole_gain": round(pole_gain, 2), "coil_len": coil_len},
            )

    return _hold(sid, sname, charts)


def detect_symmetrical_triangle(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Image 6: Converging symmetrical triangle coil -> breakout (long or short)."""
    sid = "symmetrical_triangle"
    sname = "Symmetrical Triangle Breakout"
    charts = ["img6_rentomojo_sym_triangle"]
    n = len(bars)
    if n < 32:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    window_len = min(36, n - 1)
    offset = n - 1 - window_len
    window = bars[offset : n - 1]
    swing_h = find_swing_highs(window, left=2, right=2)
    swing_l = find_swing_lows(window, left=2, right=2)
    if len(swing_h) < 2 or len(swing_l) < 2:
        return _hold(sid, sname, charts)

    upper = linear_regression_line(swing_h[-4:])
    lower = linear_regression_line(swing_l[-4:])
    if not upper or not lower:
        return _hold(sid, sname, charts)

    u_slope, u_int = upper
    l_slope, l_int = lower
    if not (u_slope < -1e-5 and l_slope > 1e-5):
        return _hold(sid, sname, charts)

    x_left = min(swing_h[-4:][0][0], swing_l[-4:][0][0])
    x_right = window_len - 1
    x_now = window_len
    left_gap = (u_slope * x_left + u_int) - (l_slope * x_left + l_int)
    right_gap = (u_slope * x_right + u_int) - (l_slope * x_right + l_int)
    if left_gap < 1.5 * atr or right_gap <= 0 or right_gap >= left_gap * 0.82:
        return _hold(sid, sname, charts)

    upper_now = u_slope * x_now + u_int
    upper_prev = u_slope * x_right + u_int
    lower_now = l_slope * x_now + l_int
    lower_prev = l_slope * x_right + l_int

    last = bars[-1]
    prev = bars[-2]
    vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
    conf = 0.63 + (0.10 if vol_ratio >= 1.1 else 0.0) + (0.07 if right_gap <= left_gap * 0.65 else 0.0)

    if last.close > upper_now + 0.05 * atr and prev.close <= upper_prev + 0.08 * atr and last.close > last.open:
        sl = min(swing_l[-1][1], min(b.low for b in window[-5:])) - 0.30 * atr
        tp = last.close + 0.75 * left_gap
        return _finalize_signal(
            strategy_id=sid,
            strategy_name=sname,
            source_charts=charts,
            action=TradeAction.BUY,
            entry=last.close,
            stop_loss=sl,
            take_profit=tp,
            atr=atr,
            min_rr=min_rr,
            confidence=conf,
            pattern_level=upper_now,
            pattern_notes=f"Symmetrical triangle upside BO above {upper_now:.2f}.",
            metadata={"direction": "long", "compression": round(right_gap / left_gap, 2)},
        )

    if last.close < lower_now - 0.05 * atr and prev.close >= lower_prev - 0.08 * atr and last.close < last.open:
        sl = max(swing_h[-1][1], max(b.high for b in window[-5:])) + 0.30 * atr
        tp = last.close - 0.75 * left_gap
        return _finalize_signal(
            strategy_id=sid,
            strategy_name=sname,
            source_charts=charts,
            action=TradeAction.SELL,
            entry=last.close,
            stop_loss=sl,
            take_profit=tp,
            atr=atr,
            min_rr=min_rr,
            confidence=conf,
            pattern_level=lower_now,
            pattern_notes=f"Symmetrical triangle downside BO below {lower_now:.2f}.",
            metadata={"direction": "short", "compression": round(right_gap / left_gap, 2)},
        )

    return _hold(sid, sname, charts)


def detect_inverse_head_and_shoulders(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Image 7: Inverse Head & Shoulders reversal breaking above neckline resistance."""
    sid = "inverse_head_and_shoulders"
    sname = "Inverse Head & Shoulders"
    charts = ["img7_aster_ihs"]
    n = len(bars)
    if n < 36:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    swings_low = find_swing_lows(bars[:-1], left=2, right=2)
    recent_lows = [(idx, lvl) for idx, lvl in swings_low if idx >= n - 68]
    if len(recent_lows) < 3:
        return _hold(sid, sname, charts)

    ls_idx, ls = recent_lows[-3]
    hd_idx, hd = recent_lows[-2]
    rs_idx, rs = recent_lows[-1]
    if rs_idx < n - 20 or hd_idx <= ls_idx + 2 or rs_idx <= hd_idx + 2:
        return _hold(sid, sname, charts)

    if not (hd < ls - 0.35 * atr and hd < rs - 0.35 * atr):
        return _hold(sid, sname, charts)

    p1 = max(b.high for b in bars[ls_idx + 1 : hd_idx])
    p2 = max(b.high for b in bars[hd_idx + 1 : rs_idx])
    neckline = max(p1, p2)
    head_depth = neckline - hd
    if head_depth < 2.2 * atr:
        return _hold(sid, sname, charts)

    if abs(ls - rs) > max(0.55 * head_depth, 1.5 * atr):
        return _hold(sid, sname, charts)

    if last.close > neckline + 0.05 * atr and prev.close <= neckline + 0.08 * atr:
        vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
        conf = 0.69 + (0.09 if vol_ratio >= 1.15 else 0.0)
        sl = rs - 0.35 * atr
        tp = neckline + 0.90 * head_depth
        return _finalize_signal(
            strategy_id=sid,
            strategy_name=sname,
            source_charts=charts,
            action=TradeAction.BUY,
            entry=last.close,
            stop_loss=sl,
            take_profit=tp,
            atr=atr,
            min_rr=min_rr,
            confidence=conf,
            pattern_level=neckline,
            pattern_notes=f"IHS neckline BO above {neckline:.2f} (head={hd:.2f}, RS={rs:.2f}).",
            metadata={"head_depth": round(head_depth, 2), "neckline": round(neckline, 2)},
        )

    return _hold(sid, sname, charts)


def detect_ema_9_21_smc_crossover(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Image 10: 9 & 21 EMA Crossover aligned with BOS/MSS + FVG/EMA dynamic retest."""
    sid = "ema_9_21_smc_crossover"
    sname = "9/21 EMA SMC Crossover"
    charts = ["img10_ema_9_21_smc"]
    n = len(bars)
    if n < 30:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = (atr_values[-1] if atr_values else atr_series(bars)[-1])
    closes = [b.close for b in bars]
    ema9 = ema_series(closes, 9)
    ema21 = ema_series(closes, 21)
    last = bars[-1]
    prev = bars[-2]

    # Bullish SMC Crossover + dynamic 9/21 EMA / FVG retest
    if ema9[-1] > ema21[-1] and last.close > last.open and last.close > ema9[-1]:
        cross_idx = None
        for k in range(n - 2, max(2, n - 18), -1):
            if ema9[k - 1] <= ema21[k - 1] and ema9[k] > ema21[k]:
                cross_idx = k
                break
        if cross_idx is not None:
            pre_cross_high = max(b.high for b in bars[max(0, cross_idx - 12) : cross_idx])
            bos_bull = any(b.close > pre_cross_high for b in bars[cross_idx:n])
            # Dynamic retest into 9/21 EMA band or recent bullish FVG
            fvg = has_recent_bullish_fvg(bars, n, lookback=14)
            touched_ema = (
                last.low <= ema9[-1] + 0.20 * atr and last.low >= ema21[-1] - 0.65 * atr
            ) or (
                prev.low <= ema9[-2] + 0.20 * atr and prev.low >= ema21[-2] - 0.65 * atr
            )
            touched_fvg = fvg is not None and min(last.low, prev.low) <= fvg[1] + 0.2 * atr
            if bos_bull and (touched_ema or touched_fvg):
                recent_swing_low = min(b.low for b in bars[max(0, cross_idx - 4) : n])
                sl = min(recent_swing_low, min(last.low, prev.low) - 0.4 * atr) - 0.25 * atr
                conf = 0.68 + (0.08 if touched_fvg else 0.0) + (0.06 if touched_ema else 0.0)
                tp = last.close + max(2.2 * atr, (last.close - sl) * min_rr)
                return _finalize_signal(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.BUY,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=conf,
                    pattern_level=ema9[-1],
                    pattern_notes=(
                        f"Bullish 9/21 EMA cross + BOS + "
                        f"{'FVG+EMA' if (touched_fvg and touched_ema) else ('FVG' if touched_fvg else 'EMA')} retest."
                    ),
                    metadata={"cross_bars_ago": n - 1 - cross_idx, "fvg_hit": touched_fvg},
                )

    # Bearish SMC Crossover mirror + dynamic 9/21 EMA / FVG retest
    if ema9[-1] < ema21[-1] and last.close < last.open and last.close < ema9[-1]:
        cross_idx = None
        for k in range(n - 2, max(2, n - 18), -1):
            if ema9[k - 1] >= ema21[k - 1] and ema9[k] < ema21[k]:
                cross_idx = k
                break
        if cross_idx is not None:
            pre_cross_low = min(b.low for b in bars[max(0, cross_idx - 12) : cross_idx])
            bos_bear = any(b.close < pre_cross_low for b in bars[cross_idx:n])
            fvg = has_recent_bearish_fvg(bars, n, lookback=14)
            touched_ema = (
                last.high >= ema9[-1] - 0.20 * atr and last.high <= ema21[-1] + 0.65 * atr
            ) or (
                prev.high >= ema9[-2] - 0.20 * atr and prev.high <= ema21[-2] + 0.65 * atr
            )
            touched_fvg = fvg is not None and max(last.high, prev.high) >= fvg[0] - 0.2 * atr
            if bos_bear and (touched_ema or touched_fvg):
                recent_swing_high = max(b.high for b in bars[max(0, cross_idx - 4) : n])
                sl = max(recent_swing_high, max(last.high, prev.high) + 0.4 * atr) + 0.25 * atr
                conf = 0.68 + (0.08 if touched_fvg else 0.0) + (0.06 if touched_ema else 0.0)
                tp = last.close - max(2.2 * atr, (sl - last.close) * min_rr)
                return _finalize_signal(
                    strategy_id=sid,
                    strategy_name=sname,
                    source_charts=charts,
                    action=TradeAction.SELL,
                    entry=last.close,
                    stop_loss=sl,
                    take_profit=tp,
                    atr=atr,
                    min_rr=min_rr,
                    confidence=conf,
                    pattern_level=ema9[-1],
                    pattern_notes=(
                        f"Bearish 9/21 EMA cross + BOS + "
                        f"{'FVG+EMA' if (touched_fvg and touched_ema) else ('FVG' if touched_fvg else 'EMA')} retest."
                    ),
                    metadata={"cross_bars_ago": n - 1 - cross_idx, "fvg_hit": touched_fvg},
                )

    return _hold(sid, sname, charts)


from xauusd_trading.strategies.pa_detectors import BATCH3_PA_STRATEGIES
from xauusd_trading.strategies.smc_detectors import BATCH2_SMC_STRATEGIES

ALL_STRATEGIES: dict[str, StrategyFn] = {
    "cup_and_handle": detect_cup_and_handle,
    "tight_range_breakout": detect_tight_range_breakout,
    "breakout_retest": detect_breakout_retest,
    "bullish_pennant": detect_bullish_pennant,
    "symmetrical_triangle": detect_symmetrical_triangle,
    "inverse_head_and_shoulders": detect_inverse_head_and_shoulders,
    "ema_9_21_smc_crossover": detect_ema_9_21_smc_crossover,
    **BATCH2_SMC_STRATEGIES,
    **BATCH3_PA_STRATEGIES,
}
