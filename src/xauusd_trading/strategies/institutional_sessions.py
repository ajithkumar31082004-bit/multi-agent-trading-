"""Module A: XAU/USD Institutional Sessions, Levels & Macro/ADR Core (5 strategies)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from xauusd_trading.schemas import parse_iso_utc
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


def _bar_dt(bar: OHLCVBar) -> datetime | None:
    try:
        return parse_iso_utc(bar.timestamp)
    except Exception:
        return None


def _compute_volume_poc(bars: Sequence[OHLCVBar], bins: int = 16) -> float:
    """Compute approximate Session Volume Profile Point of Control (POC)."""
    if not bars:
        return 0.0
    lo = min(b.low for b in bars)
    hi = max(b.high for b in bars)
    span = max(hi - lo, 1e-6)
    bucket_vol = [0.0] * bins
    for b in bars:
        mid = (b.high + b.low + b.close) / 3.0
        idx = min(bins - 1, max(0, int(((mid - lo) / span) * bins)))
        bucket_vol[idx] += max(b.volume, 1.0)
    best = max(range(bins), key=lambda i: bucket_vol[i])
    return round(lo + ((best + 0.5) / bins) * span, 2)


def _asian_session_bars(bars: Sequence[OHLCVBar]) -> list[OHLCVBar]:
    """Extract 00:00–07:00 UTC Asian session bars from the latest trading day (with fallback)."""
    dated: list[tuple[datetime, OHLCVBar]] = []
    for b in bars:
        dt = _bar_dt(b)
        if dt is not None:
            dated.append((dt, b))
    if dated:
        latest_date = dated[-1][0].date()
        asia_today = [b for dt, b in dated if dt.date() == latest_date and 0 <= dt.hour < 7]
        if len(asia_today) >= 2:
            return asia_today
        asia_any = [b for dt, b in dated[-64:] if 0 <= dt.hour < 7]
        if len(asia_any) >= 2:
            return asia_any
    # Deterministic fallback when timestamps are synthetic/undated
    if len(bars) >= 24:
        return list(bars[-24:-8])
    return list(bars[: max(2, len(bars) // 2)])


def detect_asian_range_sweep(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["A"],
    enabled: bool = True,
) -> StrategySignal:
    """Marks 00:00-07:00 UTC Asian High/Low; detects London/NY sweep & close back inside."""
    if len(bars) < 10:
        return StrategySignal(
            name="asian_range_sweep",
            category="INSTITUTIONAL",
            tier="A",
            regime_fit="session",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Asian range sweep.",
            enabled=enabled,
            weight=weight,
        )

    asia = _asian_session_bars(bars)
    asia_high = round(max(b.high for b in asia), 2)
    asia_low = round(min(b.low for b in asia), 2)
    poc = _compute_volume_poc(bars[-min(len(bars), 48) :])
    atr = atr_series(bars, 14)[-1]
    recent = bars[-3:]
    last = bars[-1]

    swept_high = max(b.high for b in recent) > asia_high + 0.05 * atr
    closed_below_high = last.close < asia_high and last.close >= asia_low
    swept_low = min(b.low for b in recent) < asia_low - 0.05 * atr
    closed_above_low = last.close > asia_low and last.close <= asia_high

    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    levels: dict[str, float] = {
        "asian_high": asia_high,
        "asian_low": asia_low,
        "poc": poc,
    }
    reason = f"Asian range [{asia_low:.2f}–{asia_high:.2f}] intact; no confirmed sweep."

    if swept_low and closed_above_low and not (swept_high and closed_below_high):
        sweep_wick = min(b.low for b in recent)
        sl = round(sweep_wick - 0.25 * atr, 2)
        tp = round(max(asia_high, poc), 2)
        direction = "LONG"
        conf = 0.78 if last.close > last.open else 0.68
        levels.update({"sweep_wick": round(sweep_wick, 2), "sl_anchor": sl, "tp_target": tp})
        reason = f"SSL sweep below Asian Low {asia_low:.2f} (wick {sweep_wick:.2f}), closed back inside."
    elif swept_high and closed_below_high:
        sweep_wick = max(b.high for b in recent)
        sl = round(sweep_wick + 0.25 * atr, 2)
        tp = round(min(asia_low, poc), 2)
        direction = "SHORT"
        conf = 0.78 if last.close < last.open else 0.68
        levels.update({"sweep_wick": round(sweep_wick, 2), "sl_anchor": sl, "tp_target": tp})
        reason = f"BSL sweep above Asian High {asia_high:.2f} (wick {sweep_wick:.2f}), closed back inside."

    _ = context
    return StrategySignal(
        name="asian_range_sweep",
        category="INSTITUTIONAL",
        tier="A",
        regime_fit="session",
        direction=direction,
        confidence=round(conf, 2),
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_session_continuation(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["A"],
    enabled: bool = True,
) -> StrategySignal:
    """Aligns HTF bias (4H/Daily) with BOS during London (07-10 UTC) or NY/Overlap (12-15 UTC)."""
    if len(bars) < 20:
        return StrategySignal(
            name="session_continuation",
            category="INSTITUTIONAL",
            tier="A",
            regime_fit="session",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for session continuation.",
            enabled=enabled,
            weight=weight,
        )

    ctx = context or {}
    last = bars[-1]
    atr = atr_series(bars, 14)[-1]
    dt = _bar_dt(last)
    if ctx.get("reference_now_utc"):
        try:
            dt = parse_iso_utc(str(ctx["reference_now_utc"]))
        except Exception:
            pass
    hour_utc = dt.hour if dt is not None else datetime.now(timezone.utc).hour
    in_killzone = (7 <= hour_utc < 10) or (12 <= hour_utc < 15)

    # Determine HTF bias from context timeframe_data if available, else wide slope
    htf_bias: SignalDirection = "NEUTRAL"
    tf_data = ctx.get("timeframe_data") or {}
    if isinstance(tf_data, dict):
        d1 = tf_data.get("D1") or {}
        h4 = tf_data.get("H4") or {}
        votes = 0
        for tf_row in (d1, h4):
            if isinstance(tf_row, dict) and tf_row.get("close") and tf_row.get("ema_50"):
                votes += 1 if float(tf_row["close"]) > float(tf_row["ema_50"]) else -1
        if votes > 0:
            htf_bias = "LONG"
        elif votes < 0:
            htf_bias = "SHORT"
    if htf_bias == "NEUTRAL":
        htf_bias = "LONG" if bars[-1].close > bars[0].close else ("SHORT" if bars[-1].close < bars[0].close else "NEUTRAL")

    sh = find_swing_highs(bars[:-1], left=2, right=2)
    sl_sw = find_swing_lows(bars[:-1], left=2, right=2)
    bos_up = bool(sh and last.close > sh[-1][1] + 0.05 * atr)
    bos_down = bool(sl_sw and last.close < sl_sw[-1][1] - 0.05 * atr)

    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    levels: dict[str, float] = {"hour_utc": float(hour_utc)}
    if sh:
        levels["bos_high"] = round(sh[-1][1], 2)
    if sl_sw:
        levels["bos_low"] = round(sl_sw[-1][1], 2)

    reason = f"UTC {hour_utc:02d}h ({'killzone' if in_killzone else 'off-peak'}); HTF={htf_bias}, no aligned BOS."
    if in_killzone and htf_bias == "LONG" and bos_up:
        stop = round((sl_sw[-1][1] if sl_sw else last.low) - 0.3 * atr, 2)
        risk = max(last.close - stop, 0.5 * atr)
        direction = "LONG"
        conf = 0.80
        levels.update({"entry": round(last.close, 2), "sl_anchor": stop, "tp_2r": round(last.close + 2.0 * risk, 2)})
        reason = f"Killzone {hour_utc:02d}h UTC: HTF LONG aligned with bullish BOS (1:2 R:R)."
    elif in_killzone and htf_bias == "SHORT" and bos_down:
        stop = round((sh[-1][1] if sh else last.high) + 0.3 * atr, 2)
        risk = max(stop - last.close, 0.5 * atr)
        direction = "SHORT"
        conf = 0.80
        levels.update({"entry": round(last.close, 2), "sl_anchor": stop, "tp_2r": round(last.close - 2.0 * risk, 2)})
        reason = f"Killzone {hour_utc:02d}h UTC: HTF SHORT aligned with bearish BOS (1:2 R:R)."
    elif not in_killzone and ((htf_bias == "LONG" and bos_up) or (htf_bias == "SHORT" and bos_down)):
        direction = htf_bias
        conf = 0.45
        reason = f"Aligned {htf_bias} BOS outside London/NY killzone ({hour_utc:02d}h UTC); confidence dampened."

    return StrategySignal(
        name="session_continuation",
        category="INSTITUTIONAL",
        tier="A",
        regime_fit="session",
        direction=direction,
        confidence=round(conf, 2),
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_opening_range_breakout(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["A"],
    enabled: bool = True,
) -> StrategySignal:
    """Marks first 30m open range; requires >=1.5x avg volume + PDH/PDL/Weekly Open confluence."""
    if len(bars) < 16:
        return StrategySignal(
            name="opening_range_breakout",
            category="INSTITUTIONAL",
            tier="A",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Opening Range Breakout.",
            enabled=enabled,
            weight=weight,
        )

    orb_window = bars[-6:-2]
    orb_high = round(max(b.high for b in orb_window), 2)
    orb_low = round(min(b.low for b in orb_window), 2)
    last = bars[-1]
    prev = bars[-2]
    atr = atr_series(bars, 14)[-1]
    base_vol = avg_volume(bars, len(bars) - 1, window=20)
    vol_ratio = (last.volume / base_vol) if base_vol > 0 else 1.0

    # Derive PDH/PDL & Weekly Open from earlier window
    prior = bars[:-6]
    pdh = round(max(b.high for b in prior), 2)
    pdl = round(min(b.low for b in prior), 2)
    weekly_open = round(bars[0].open, 2)
    has_confluence_up = (abs(orb_high - pdh) <= 1.5 * atr) or (abs(orb_high - weekly_open) <= 1.5 * atr)
    has_confluence_dn = (abs(orb_low - pdl) <= 1.5 * atr) or (abs(orb_low - weekly_open) <= 1.5 * atr)

    levels = {
        "orb_high": orb_high,
        "orb_low": orb_low,
        "pdh": pdh,
        "pdl": pdl,
        "weekly_open": weekly_open,
        "volume_ratio": round(vol_ratio, 2),
    }
    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    reason = f"ORB [{orb_low:.2f}–{orb_high:.2f}] awaiting >=1.5x vol breakout (vol={vol_ratio:.2f}x)."

    broke_up = last.close > orb_high and prev.low <= orb_high + 0.35 * atr
    broke_dn = last.close < orb_low and prev.high >= orb_low - 0.35 * atr

    if broke_up and vol_ratio >= 1.5:
        direction = "LONG"
        conf = 0.80 if has_confluence_up else 0.66
        levels["sl_anchor"] = round(orb_low - 0.25 * atr, 2)
        reason = f"ORB LONG breakout > {orb_high:.2f} on {vol_ratio:.2f}x volume (conf={has_confluence_up})."
    elif broke_dn and vol_ratio >= 1.5:
        direction = "SHORT"
        conf = 0.80 if has_confluence_dn else 0.66
        levels["sl_anchor"] = round(orb_high + 0.25 * atr, 2)
        reason = f"ORB SHORT breakdown < {orb_low:.2f} on {vol_ratio:.2f}x volume (conf={has_confluence_dn})."

    _ = context
    return StrategySignal(
        name="opening_range_breakout",
        category="INSTITUTIONAL",
        tier="A",
        regime_fit="breakout",
        direction=direction,
        confidence=round(conf, 2),
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_institutional_levels(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Tracks PDH/PDL, Weekly/Monthly Open, and Session Volume Profile POC."""
    if len(bars) < 12:
        return StrategySignal(
            name="institutional_levels",
            category="INSTITUTIONAL",
            tier="B",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for institutional levels.",
            enabled=enabled,
            weight=weight,
        )

    prior = bars[:-12] if len(bars) >= 24 else bars[:-4]
    pdh = round(max(b.high for b in prior), 2)
    pdl = round(min(b.low for b in prior), 2)
    weekly_open = round(bars[max(0, len(bars) - 32)].open, 2)
    monthly_open = round(bars[0].open, 2)
    poc = _compute_volume_poc(bars[-min(len(bars), 48) :])
    last = bars[-1]
    atr = atr_series(bars, 14)[-1]

    levels = {
        "pdh": pdh,
        "pdl": pdl,
        "weekly_open": weekly_open,
        "monthly_open": monthly_open,
        "poc": poc,
    }
    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    reason = f"Tracking PDH={pdh:.2f}, PDL={pdl:.2f}, WO={weekly_open:.2f}, POC={poc:.2f}."

    if abs(last.low - pdl) <= 0.6 * atr and last.close > pdl:
        direction = "LONG"
        conf = 0.68
        levels["sl_anchor"] = round(min(last.low, pdl) - 0.3 * atr, 2)
        reason = f"Bullish defense near PDL {pdl:.2f} (POC magnet {poc:.2f})."
    elif abs(last.high - pdh) <= 0.6 * atr and last.close < pdh:
        direction = "SHORT"
        conf = 0.68
        levels["sl_anchor"] = round(max(last.high, pdh) + 0.3 * atr, 2)
        reason = f"Bearish rejection near PDH {pdh:.2f} (POC magnet {poc:.2f})."
    elif last.close > poc + 0.25 * atr and last.close > weekly_open:
        direction = "LONG"
        conf = 0.54
        reason = f"Acceptance above POC {poc:.2f} and Weekly Open {weekly_open:.2f}."
    elif last.close < poc - 0.25 * atr and last.close < weekly_open:
        direction = "SHORT"
        conf = 0.54
        reason = f"Acceptance below POC {poc:.2f} and Weekly Open {weekly_open:.2f}."

    _ = context
    return StrategySignal(
        name="institutional_levels",
        category="INSTITUTIONAL",
        tier="B",
        regime_fit="ranging",
        direction=direction,
        confidence=round(conf, 2),
        key_levels=levels,
        reason=reason,
        enabled=enabled,
        weight=weight,
    )


def detect_macro_adr_filter(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Tracks ADR exhaustion (>50% used in Asia warns of reversal) + optional DXY/US10Y bias."""
    if len(bars) < 10:
        return StrategySignal(
            name="macro_adr_filter",
            category="INSTITUTIONAL",
            tier="B",
            regime_fit="macro",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for ADR/macro filter.",
            enabled=enabled,
            weight=weight,
        )

    ctx = context or {}
    # Approximate ADR from context D1 ATR or rolling 24-bar range
    tf_data = ctx.get("timeframe_data") or {}
    d1_atr = None
    if isinstance(tf_data, dict) and isinstance(tf_data.get("D1"), dict):
        raw_atr = tf_data["D1"].get("atr_14")
        if isinstance(raw_atr, (int, float)) and raw_atr > 0:
            d1_atr = float(raw_atr)
    adr = round(d1_atr if d1_atr else max(max(b.high for b in bars) - min(b.low for b in bars), 1.0), 2)

    asia = _asian_session_bars(bars)
    asia_range = round(max(b.high for b in asia) - min(b.low for b in asia), 2)
    adr_used_pct = round((asia_range / max(adr, 1e-6)) * 100.0, 1)
    exhausted = adr_used_pct > 50.0

    # Optional DXY / US10Y real-yield inverse correlation bias (gracefully neutral if absent)
    macro_inputs = ctx.get("macro_inputs") or {}
    dxy_chg = macro_inputs.get("dxy_change_pct") if isinstance(macro_inputs, dict) else None
    yield_chg = macro_inputs.get("us10y_change_bps") if isinstance(macro_inputs, dict) else None
    macro_score = 0.0
    if isinstance(dxy_chg, (int, float)):
        macro_score += -0.5 if dxy_chg > 0.15 else (0.5 if dxy_chg < -0.15 else 0.0)
    if isinstance(yield_chg, (int, float)):
        macro_score += -0.5 if yield_chg > 2.0 else (0.5 if yield_chg < -2.0 else 0.0)

    direction: SignalDirection = "NEUTRAL"
    conf = 0.0
    if macro_score >= 0.5:
        direction = "LONG"
        conf = min(0.85, 0.50 + macro_score * 0.28)
    elif macro_score <= -0.5:
        direction = "SHORT"
        conf = min(0.85, 0.50 + abs(macro_score) * 0.28)
    if exhausted and conf > 0:
        conf = round(max(0.25, conf * 0.72), 2)

    exhaust_note = (
        f"ADR EXHAUSTION WARNING: Asia used {adr_used_pct:.1f}% of ADR ({asia_range:.2f}/{adr:.2f}) — watch for London reversal."
        if exhausted
        else f"Asia used {adr_used_pct:.1f}% of ADR ({asia_range:.2f}/{adr:.2f})."
    )
    macro_note = (
        f" Macro DXY/US10Y score={macro_score:+.1f}."
        if (dxy_chg is not None or yield_chg is not None)
        else " Macro DXY/US10Y unavailable (neutral)."
    )

    return StrategySignal(
        name="macro_adr_filter",
        category="INSTITUTIONAL",
        tier="B",
        regime_fit="macro",
        direction=direction,
        confidence=round(conf, 2),
        key_levels={
            "adr": adr,
            "asia_range": asia_range,
            "adr_used_pct": adr_used_pct,
            "adr_exhausted": 1.0 if exhausted else 0.0,
            "macro_score": round(macro_score, 2),
        },
        reason=exhaust_note + macro_note,
        enabled=enabled,
        weight=weight,
    )
