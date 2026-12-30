"""Batch 2 SMC, Price-Action & Market-Structure strategy detectors (7 strategies).

Derived strictly from the second batch of 10 uploaded strategy guides:
- `smc_impulse_correction` (Impulse & Correction + OB/FVG entry zone)
- `open_sweep_po3` (Power of 3 / Open-Price Liquidity Sweep below/above open)
- `ihs_neckline_retest` (Inverse H&S waiting strictly for neckline break & retest)
- `external_internal_bos` (HTF External bias + LTF Internal BOS precision entry)
- `fibonacci_golden_zone` (38.2%-61.8% retracement confirmation model)
- `liquidity_sweep_choch` (Valid close-confirmed CHoCH / Major CHoCH reversal)
- `valid_bos_continuation` (Valid close-confirmed BOS trend continuation)

All detectors are strictly causal (zero look-ahead) and ATR-normalized.
"""

from __future__ import annotations

from collections.abc import Sequence

from xauusd_trading.schemas import TradeAction
from xauusd_trading.strategies.indicators import (
    atr_series,
    avg_volume,
    ema_series,
    find_swing_highs,
    find_swing_lows,
    has_recent_bearish_fvg,
    has_recent_bullish_fvg,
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


def detect_smc_impulse_correction(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Image 1: Impulse BOS -> Correction into Bullish/Bearish FVG or Order Block."""
    sid = "smc_impulse_correction"
    sname = "SMC Impulse & Correction"
    charts = ["b2_img1_impulse_correction_smc"]
    n = len(bars)
    if n < 28:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    swing_h = find_swing_highs(bars[:-2], left=2, right=2)
    swing_l = find_swing_lows(bars[:-2], left=2, right=2)

    # Bullish: prior BOS up + FVG pullback bounce
    if last.close > last.open and len(swing_h) >= 2 and swing_l:
        prev_sh_idx, prev_sh = swing_h[-2]
        last_sh_idx, last_sh = swing_h[-1]
        if last_sh > prev_sh + 0.25 * atr and last_sh_idx >= n - 18 and prev_sh_idx < last_sh_idx:
            fvg = has_recent_bullish_fvg(bars, n - 1, lookback=18)
            ob_low = min(b.low for b in bars[max(0, prev_sh_idx) : last_sh_idx])
            if fvg is not None:
                zone_low, zone_high = fvg
                pulled_back = min(last.low, prev.low) <= zone_high + 0.25 * atr and min(last.low, prev.low) >= ob_low - 0.3 * atr
                if pulled_back and last.close > prev.close and last.close > zone_high:
                    sl = min(last.low, prev.low, zone_low) - 0.35 * atr
                    tp = max(last_sh, last.close + (last.close - sl) * min_rr)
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
                        pattern_level=zone_high,
                        pattern_notes=f"Bullish BOS + correction into FVG [{zone_low:.2f}-{zone_high:.2f}].",
                        metadata={"direction": "long", "bsl_target": round(last_sh, 2)},
                    )

    # Bearish mirror: prior BOS down + bearish FVG pullback rejection
    if last.close < last.open and len(swing_l) >= 2 and swing_h:
        prev_sl_idx, prev_sl = swing_l[-2]
        last_sl_idx, last_sl = swing_l[-1]
        if last_sl < prev_sl - 0.25 * atr and last_sl_idx >= n - 18 and prev_sl_idx < last_sl_idx:
            fvg = has_recent_bearish_fvg(bars, n - 1, lookback=18)
            ob_high = max(b.high for b in bars[max(0, prev_sl_idx) : last_sl_idx])
            if fvg is not None:
                zone_low, zone_high = fvg
                pulled_back = max(last.high, prev.high) >= zone_low - 0.25 * atr and max(last.high, prev.high) <= ob_high + 0.3 * atr
                if pulled_back and last.close < prev.close and last.close < zone_low:
                    sl = max(last.high, prev.high, zone_high) + 0.35 * atr
                    tp = min(last_sl, last.close - (sl - last.close) * min_rr)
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
                        pattern_level=zone_low,
                        pattern_notes=f"Bearish BOS + correction into FVG [{zone_low:.2f}-{zone_high:.2f}].",
                        metadata={"direction": "short", "ssl_target": round(last_sl, 2)},
                    )

    return _hold(sid, sname, charts)


def detect_open_sweep_po3(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Image 2: Power-of-3 open-price sweep (buy below open in uptrend, mirror short)."""
    sid = "open_sweep_po3"
    sname = "Open-Price Sweep (PO3)"
    charts = ["b2_img2_buy_below_open_po3"]
    n = len(bars)
    if n < 24:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    closes = [b.close for b in bars]
    ema21 = ema_series(closes, 21)
    last = bars[-1]

    # Reference block open = open of bar 3 steps back (simulates HTF candle open across LTF bars)
    ref_window = bars[n - 4 : n]
    anchor_open = ref_window[0].open
    window_low = min(b.low for b in ref_window)
    window_high = max(b.high for b in ref_window)
    prev_below = any(b.low < anchor_open - 0.18 * atr for b in ref_window[:-1]) or last.low < anchor_open - 0.25 * atr
    prev_above = any(b.high > anchor_open + 0.18 * atr for b in ref_window[:-1]) or last.high > anchor_open + 0.25 * atr

    # Bullish PO3: HTF trend bullish (price >= EMA-21 before sweep), sweeps below open, reclaims above open
    if ema21[-4] >= ema21[-10] and prev_below and last.close > anchor_open + 0.05 * atr and last.close > last.open:
        lower_wick = min(last.open, last.close) - last.low
        body = abs(last.close - last.open)
        if body >= 0.25 * atr or lower_wick >= 0.35 * atr:
            sl = window_low - 0.25 * atr
            tp = last.close + max(2.0 * atr, (last.close - sl) * min_rr)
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
                confidence=0.68,
                pattern_level=anchor_open,
                pattern_notes=f"Bullish PO3: swept SSL below open {anchor_open:.2f} (low={window_low:.2f}) & reclaimed.",
                metadata={"anchor_open": round(anchor_open, 2), "direction": "long"},
            )

    # Bearish PO3 mirror: HTF trend bearish, sweeps above open, rejects back below open
    if ema21[-4] <= ema21[-10] and prev_above and last.close < anchor_open - 0.05 * atr and last.close < last.open:
        upper_wick = last.high - max(last.open, last.close)
        body = abs(last.close - last.open)
        if body >= 0.25 * atr or upper_wick >= 0.35 * atr:
            sl = window_high + 0.25 * atr
            tp = last.close - max(2.0 * atr, (sl - last.close) * min_rr)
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
                confidence=0.68,
                pattern_level=anchor_open,
                pattern_notes=f"Bearish PO3: swept BSL above open {anchor_open:.2f} (high={window_high:.2f}) & rejected.",
                metadata={"anchor_open": round(anchor_open, 2), "direction": "short"},
            )

    return _hold(sid, sname, charts)


def detect_ihs_neckline_retest(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Image 3: Inverse H&S waiting strictly for neckline break & retest bounce."""
    sid = "ihs_neckline_retest"
    sname = "IHS Neckline Retest"
    charts = ["b2_img3_ihs_retest"]
    n = len(bars)
    if n < 38:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    if last.close <= last.open:
        return _hold(sid, sname, charts)

    swings_low = find_swing_lows(bars[:-4], left=2, right=2)
    recent_lows = [(idx, lvl) for idx, lvl in swings_low if idx >= n - 72]
    if len(recent_lows) < 3:
        return _hold(sid, sname, charts)

    ls_idx, ls = recent_lows[-3]
    hd_idx, hd = recent_lows[-2]
    rs_idx, rs = recent_lows[-1]
    if hd_idx <= ls_idx + 2 or rs_idx <= hd_idx + 2:
        return _hold(sid, sname, charts)
    if not (hd < ls - 0.35 * atr and hd < rs - 0.35 * atr):
        return _hold(sid, sname, charts)

    p1 = max(b.high for b in bars[ls_idx + 1 : hd_idx])
    p2 = max(b.high for b in bars[hd_idx + 1 : rs_idx])
    neckline = max(p1, p2)
    head_depth = neckline - hd
    if head_depth < 2.0 * atr or abs(ls - rs) > max(0.6 * head_depth, 1.5 * atr):
        return _hold(sid, sname, charts)

    # Require prior close break above neckline, then recent pullback retest touching neckline
    after_rs = bars[rs_idx + 1 : n - 1]
    if len(after_rs) < 2 or not any(b.close > neckline + 0.15 * atr for b in after_rs):
        return _hold(sid, sname, charts)

    retest_bars = bars[n - 4 : n - 1]
    retest_low = min(b.low for b in retest_bars)
    touched = (neckline - 0.65 * atr) <= retest_low <= (neckline + 0.55 * atr)
    held = all(b.close >= neckline - 0.30 * atr for b in retest_bars)
    if not (touched and held):
        return _hold(sid, sname, charts)

    if last.close > neckline + 0.08 * atr and last.close > prev.close:
        sl = min(rs, retest_low - 0.25 * atr) - 0.20 * atr
        # Cap stop below neckline retest if RS is far (> 4 ATR) while respecting risk math
        if last.close - sl > 4.2 * atr:
            sl = retest_low - 0.40 * atr
        tp = neckline + head_depth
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
            pattern_level=neckline,
            pattern_notes=f"IHS neckline break+retest bounce @ {neckline:.2f} (H={head_depth:.2f}).",
            metadata={"neckline": round(neckline, 2), "head_depth": round(head_depth, 2)},
        )

    return _hold(sid, sname, charts)


def detect_external_internal_bos(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Image 4: External (major HH/HL or LH/LL) bias + Internal minor BOS entry."""
    sid = "external_internal_bos"
    sname = "External/Internal Structure BOS"
    charts = ["b2_img4_external_vs_internal"]
    n = len(bars)
    if n < 40:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]

    # External structure = wide causal swings (major highs/lows)
    ext_h = find_swing_highs(bars, left=4, right=3)
    ext_l = find_swing_lows(bars, left=4, right=3)
    # Internal structure = tight causal swings (minor highs/lows)
    int_h = find_swing_highs(bars[:-1], left=1, right=1)
    int_l = find_swing_lows(bars[:-1], left=1, right=1)
    if len(ext_h) < 2 or len(ext_l) < 2 or not int_h or not int_l:
        return _hold(sid, sname, charts)

    ext_bull = ext_h[-1][1] > ext_h[-2][1] and ext_l[-1][1] > ext_l[-2][1]
    ext_bear = ext_h[-1][1] < ext_h[-2][1] and ext_l[-1][1] < ext_l[-2][1]

    if ext_bull and last.close > last.open:
        minor_res = int_h[-1][1]
        minor_sup = int_l[-1][1]
        if last.close > minor_res + 0.08 * atr and prev.close <= minor_res + 0.05 * atr and minor_sup > ext_l[-1][1]:
            sl = minor_sup - 0.30 * atr
            tp = max(ext_h[-1][1] + 0.5 * atr, last.close + (last.close - sl) * min_rr)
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
                pattern_level=minor_res,
                pattern_notes=f"Bullish External HH/HL + Internal BOS above {minor_res:.2f}.",
                metadata={"external_trend": "bullish"},
            )

    if ext_bear and last.close < last.open:
        minor_sup = int_l[-1][1]
        minor_res = int_h[-1][1]
        if last.close < minor_sup - 0.08 * atr and prev.close >= minor_sup - 0.05 * atr and minor_res < ext_h[-1][1]:
            sl = minor_res + 0.30 * atr
            tp = min(ext_l[-1][1] - 0.5 * atr, last.close - (sl - last.close) * min_rr)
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
                pattern_level=minor_sup,
                pattern_notes=f"Bearish External LH/LL + Internal BOS below {minor_sup:.2f}.",
                metadata={"external_trend": "bearish"},
            )

    return _hold(sid, sname, charts)


def detect_fibonacci_golden_zone(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Image 5: 38.2%-61.8% Fibonacci retracement zone + confirmation candle."""
    sid = "fibonacci_golden_zone"
    sname = "Fibonacci 38.2–61.8% Retracement"
    charts = ["b2_img5_fibonacci_retracement"]
    n = len(bars)
    if n < 30:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    swing_h = find_swing_highs(bars[:-2], left=2, right=2)
    swing_l = find_swing_lows(bars[:-2], left=2, right=2)
    if not swing_h or not swing_l:
        return _hold(sid, sname, charts)

    # Bullish retracement: most recent swing is high after a lower swing low
    last_h_idx, last_h = swing_h[-1]
    last_l_idx, last_l = swing_l[-1]
    if last_l_idx < last_h_idx and last_h_idx >= n - 24:
        leg = last_h - last_l
        if leg >= 3.0 * atr and last.close > last.open:
            fib_382 = last_h - 0.382 * leg
            fib_618 = last_h - 0.618 * leg
            fib_786 = last_h - 0.786 * leg
            retrace_low = min(last.low, prev.low)
            in_zone = (fib_618 - 0.25 * atr) <= retrace_low <= (fib_382 + 0.15 * atr)
            if in_zone and last.close > prev.close and last.close > fib_618:
                fvg = has_recent_bullish_fvg(bars, n, lookback=16)
                conf = 0.68 + (0.09 if fvg is not None else 0.0)
                sl = min(retrace_low, fib_786) - 0.20 * atr
                tp = max(last_h, last.close + (last.close - sl) * min_rr)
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
                    confidence=conf,
                    pattern_level=fib_618,
                    pattern_notes=f"Bullish Fib 38.2–61.8% bounce [{fib_618:.2f}-{fib_382:.2f}] targeting {last_h:.2f}.",
                    metadata={"fib_382": round(fib_382, 2), "fib_618": round(fib_618, 2), "direction": "long"},
                )

    # Bearish mirror: most recent swing is low after a higher swing high
    if last_h_idx < last_l_idx and last_l_idx >= n - 24:
        leg = last_h - last_l
        if leg >= 3.0 * atr and last.close < last.open:
            fib_382 = last_l + 0.382 * leg
            fib_618 = last_l + 0.618 * leg
            fib_786 = last_l + 0.786 * leg
            retrace_high = max(last.high, prev.high)
            in_zone = (fib_382 - 0.15 * atr) <= retrace_high <= (fib_618 + 0.25 * atr)
            if in_zone and last.close < prev.close and last.close < fib_618:
                fvg = has_recent_bearish_fvg(bars, n, lookback=16)
                conf = 0.68 + (0.09 if fvg is not None else 0.0)
                sl = max(retrace_high, fib_786) + 0.20 * atr
                tp = min(last_l, last.close - (sl - last.close) * min_rr)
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
                    confidence=conf,
                    pattern_level=fib_618,
                    pattern_notes=f"Bearish Fib 38.2–61.8% reject [{fib_382:.2f}-{fib_618:.2f}] targeting {last_l:.2f}.",
                    metadata={"fib_382": round(fib_382, 2), "fib_618": round(fib_618, 2), "direction": "short"},
                )

    return _hold(sid, sname, charts)


def detect_liquidity_sweep_choch(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Images 6, 8, 9: Valid close-confirmed CHoCH / Major CHoCH reversal."""
    sid = "liquidity_sweep_choch"
    sname = "Valid CHoCH / M-CHoCH Reversal"
    charts = ["b2_img6_day7_choch", "b2_img8_day9_mchoch", "b2_img9_day10_valid_choch"]
    n = len(bars)
    if n < 34:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    body = abs(last.close - last.open)
    if body < 0.25 * atr:
        return _hold(sid, sname, charts, "Weak candle body (false CHoCH filter).")

    swing_h = find_swing_highs(bars[:-1], left=3, right=2)
    swing_l = find_swing_lows(bars[:-1], left=3, right=2)
    if len(swing_h) < 2 or len(swing_l) < 2:
        return _hold(sid, sname, charts)

    # Bearish CHoCH: prior uptrend (HH + HL), strong close breaks last major HL
    if swing_h[-1][1] > swing_h[-2][1] and swing_l[-1][1] > swing_l[-2][1]:
        last_hl = swing_l[-1][1]
        if last.close < last_hl - 0.12 * atr and prev.close >= last_hl - 0.05 * atr and last.close < last.open:
            swept_high = max(b.high for b in bars[max(0, swing_h[-1][0]) : n]) >= swing_h[-1][1]
            conf = 0.67 + (0.10 if swept_high else 0.0)
            sl = max(last.high, prev.high, swing_h[-1][1] if (swing_h[-1][1] - last.close) <= 3.5 * atr else last.high) + 0.30 * atr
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
                confidence=conf,
                pattern_level=last_hl,
                pattern_notes=f"Valid Bearish M-CHoCH close below HL {last_hl:.2f} (sweep={swept_high}).",
                metadata={"direction": "short", "liquidity_sweep": swept_high},
            )

    # Bullish CHoCH: prior downtrend (LH + LL), strong close breaks last major LH
    if swing_h[-1][1] < swing_h[-2][1] and swing_l[-1][1] < swing_l[-2][1]:
        last_lh = swing_h[-1][1]
        if last.close > last_lh + 0.12 * atr and prev.close <= last_lh + 0.05 * atr and last.close > last.open:
            swept_low = min(b.low for b in bars[max(0, swing_l[-1][0]) : n]) <= swing_l[-1][1]
            conf = 0.67 + (0.10 if swept_low else 0.0)
            sl = min(last.low, prev.low, swing_l[-1][1] if (last.close - swing_l[-1][1]) <= 3.5 * atr else last.low) - 0.30 * atr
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
                confidence=conf,
                pattern_level=last_lh,
                pattern_notes=f"Valid Bullish M-CHoCH close above LH {last_lh:.2f} (sweep={swept_low}).",
                metadata={"direction": "long", "liquidity_sweep": swept_low},
            )

    return _hold(sid, sname, charts)


def detect_valid_bos_continuation(
    bars: Sequence[OHLCVBar],
    *,
    atr_values: Sequence[float] | None = None,
    min_rr: float = 2.0,
) -> StrategySignal:
    """Batch 2 Images 7 & 9: Strict close-confirmed BOS trend continuation (filters false breaks)."""
    sid = "valid_bos_continuation"
    sname = "Valid BOS Trend Continuation"
    charts = ["b2_img7_day6_bos", "b2_img9_day10_valid_bos"]
    n = len(bars)
    if n < 30:
        return _hold(sid, sname, charts, "Insufficient bars.")

    atr = atr_values[-1] if atr_values else atr_series(bars)[-1]
    last = bars[-1]
    prev = bars[-2]
    body = abs(last.close - last.open)
    vol_ratio = (last.volume / max(avg_volume(bars, n - 1), 1.0)) if last.volume > 0 else 1.0
    if body < 0.35 * atr:
        return _hold(sid, sname, charts, "Insufficient displacement body.")

    swing_h = find_swing_highs(bars[:-1], left=2, right=2)
    swing_l = find_swing_lows(bars[:-1], left=2, right=2)
    if len(swing_h) < 2 or len(swing_l) < 2:
        return _hold(sid, sname, charts)

    # Valid Bullish BOS: uptrend HL + strong close clearly above previous HH
    if swing_l[-1][1] > swing_l[-2][1] and last.close > last.open:
        prev_hh = swing_h[-1][1]
        if last.close > prev_hh + 0.15 * atr and prev.close <= prev_hh + 0.05 * atr:
            sl = swing_l[-1][1] - 0.30 * atr
            if last.close - sl > 4.5 * atr:
                sl = min(last.low, prev.low) - 0.50 * atr
            conf = 0.66 + (0.10 if vol_ratio >= 1.15 else 0.0) + (0.06 if body >= 0.7 * atr else 0.0)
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
                confidence=conf,
                pattern_level=prev_hh,
                pattern_notes=f"Valid Bullish BOS close above {prev_hh:.2f} (body={body / atr:.2f} ATR).",
                metadata={"direction": "long", "vol_ratio": round(vol_ratio, 2)},
            )

    # Valid Bearish BOS: downtrend LH + strong close clearly below previous LL
    if swing_h[-1][1] < swing_h[-2][1] and last.close < last.open:
        prev_ll = swing_l[-1][1]
        if last.close < prev_ll - 0.15 * atr and prev.close >= prev_ll - 0.05 * atr:
            sl = swing_h[-1][1] + 0.30 * atr
            if sl - last.close > 4.5 * atr:
                sl = max(last.high, prev.high) + 0.50 * atr
            conf = 0.66 + (0.10 if vol_ratio >= 1.15 else 0.0) + (0.06 if body >= 0.7 * atr else 0.0)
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
                confidence=conf,
                pattern_level=prev_ll,
                pattern_notes=f"Valid Bearish BOS close below {prev_ll:.2f} (body={body / atr:.2f} ATR).",
                metadata={"direction": "short", "vol_ratio": round(vol_ratio, 2)},
            )

    return _hold(sid, sname, charts)


BATCH2_SMC_STRATEGIES = {
    "smc_impulse_correction": detect_smc_impulse_correction,
    "open_sweep_po3": detect_open_sweep_po3,
    "ihs_neckline_retest": detect_ihs_neckline_retest,
    "external_internal_bos": detect_external_internal_bos,
    "fibonacci_golden_zone": detect_fibonacci_golden_zone,
    "liquidity_sweep_choch": detect_liquidity_sweep_choch,
    "valid_bos_continuation": detect_valid_bos_continuation,
}
