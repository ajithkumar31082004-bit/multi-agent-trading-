"""Module F: Alternate Chart Noise Filters & Experimental Telemetry (3 strategies).

`heikin_ashi` and `renko` are smoothed trend filters ONLY — never used for execution pricing.
`moon_phases` is experimental telemetry with default weight 0.0 unless explicitly overridden.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from xauusd_trading.schemas import parse_iso_utc
from xauusd_trading.strategies.indicators import atr_series
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    SignalDirection,
    StrategySignal,
)

# Known reference new moon epoch: 2000-01-06 18:14 UTC; synodic period = 29.53058867 days
_SYNODIC_DAYS = 29.53058867
_NEW_MOON_REF = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)


def detect_heikin_ashi(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Smoothed Heikin-Ashi trend & body-strength filter (never used for execution price)."""
    _ = context
    if len(bars) < 4:
        return StrategySignal(
            name="heikin_ashi",
            category="ALT",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Heikin-Ashi.",
            enabled=enabled,
            weight=weight,
        )
    ha_open = (bars[0].open + bars[0].close) / 2.0
    streak = 0
    last_dir: SignalDirection = "NEUTRAL"
    last_ha_open = ha_open
    last_ha_close = bars[0].close
    for b in bars:
        ha_close = (b.open + b.high + b.low + b.close) / 4.0
        d: SignalDirection = "LONG" if ha_close >= ha_open else "SHORT"
        if d == last_dir:
            streak += 1
        else:
            last_dir = d
            streak = 1
        last_ha_open, last_ha_close = ha_open, ha_close
        ha_open = (ha_open + ha_close) / 2.0

    direction: SignalDirection = last_dir if streak >= 2 else "NEUTRAL"
    conf = round(min(0.80, 0.45 + 0.08 * min(streak, 4)), 2) if direction != "NEUTRAL" else 0.0
    return StrategySignal(
        name="heikin_ashi",
        category="ALT",
        tier="C",
        regime_fit="trending",
        direction=direction,
        confidence=conf,
        key_levels={"ha_close": round(last_ha_close, 2), "ha_open": round(last_ha_open, 2), "ha_streak": float(streak)},
        reason=f"Heikin-Ashi {streak}-bar {last_dir} filter (indicator only).",
        enabled=enabled,
        weight=weight,
    )


def detect_renko(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Fixed ATR-sized Renko brick trend filter (never used for execution price)."""
    _ = context
    if len(bars) < 8:
        return StrategySignal(
            name="renko",
            category="ALT",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Renko bricks.",
            enabled=enabled,
            weight=weight,
        )
    brick = max(atr_series(bars, 14)[-1] * 0.75, bars[-1].close * 0.0005)
    anchor = bars[0].close
    bricks: list[SignalDirection] = []
    for b in bars[1:]:
        diff = b.close - anchor
        while diff >= brick:
            bricks.append("LONG")
            anchor += brick
            diff -= brick
        while diff <= -brick:
            bricks.append("SHORT")
            anchor -= brick
            diff += brick

    if not bricks:
        return StrategySignal(
            name="renko",
            category="ALT",
            tier="C",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={"brick_size": round(brick, 2), "brick_count": 0.0},
            reason=f"No new Renko brick (brick={brick:.2f}).",
            enabled=enabled,
            weight=weight,
        )
    last_dir = bricks[-1]
    streak = 0
    for d in reversed(bricks):
        if d == last_dir:
            streak += 1
        else:
            break
    direction: SignalDirection = last_dir if streak >= 2 else "NEUTRAL"
    conf = round(min(0.78, 0.45 + 0.09 * min(streak, 4)), 2) if direction != "NEUTRAL" else 0.0
    return StrategySignal(
        name="renko",
        category="ALT",
        tier="C",
        regime_fit="trending",
        direction=direction,
        confidence=conf,
        key_levels={"brick_size": round(brick, 2), "brick_streak": float(streak), "brick_count": float(len(bricks))},
        reason=f"Renko {streak}-brick {last_dir} filter (brick={brick:.2f}, indicator only).",
        enabled=enabled,
        weight=weight,
    )


def detect_moon_phases(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["EXP"],
    enabled: bool = True,
) -> StrategySignal:
    """Astronomical lunar phase calculator (Tier EXP telemetry-only unless weighted > 0)."""
    dt = datetime.now(timezone.utc)
    ref_ts = (context or {}).get("reference_now_utc") or (bars[-1].timestamp if bars else None)
    if ref_ts:
        try:
            dt = parse_iso_utc(str(ref_ts))
        except Exception:
            pass
    days_since = (dt - _NEW_MOON_REF).total_seconds() / 86400.0
    cycle_pos = (days_since % _SYNODIC_DAYS) / _SYNODIC_DAYS  # 0.0 = New Moon, 0.5 = Full Moon
    if cycle_pos < 0.06 or cycle_pos >= 0.94:
        phase = "New Moon"
    elif cycle_pos < 0.25:
        phase = "Waxing Crescent"
    elif cycle_pos < 0.31:
        phase = "First Quarter"
    elif cycle_pos < 0.44:
        phase = "Waxing Gibbous"
    elif cycle_pos < 0.56:
        phase = "Full Moon"
    elif cycle_pos < 0.75:
        phase = "Waning Gibbous"
    elif cycle_pos < 0.81:
        phase = "Last Quarter"
    else:
        phase = "Waning Crescent"

    return StrategySignal(
        name="moon_phases",
        category="ALT",
        tier="EXP",
        regime_fit="macro",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels={"lunar_cycle_pct": round(cycle_pos * 100.0, 1)},
        reason=f"Lunar phase: {phase} ({cycle_pos * 100.0:.1f}% cycle) — experimental telemetry only.",
        enabled=enabled,
        weight=weight,
    )
