"""Pure-Python causal technical indicator helpers (no numpy/pandas dependency)."""

from __future__ import annotations

from collections.abc import Sequence

from xauusd_trading.strategies.models import OHLCVBar


def ema_series(values: Sequence[float], period: int) -> list[float]:
    """Compute causal Exponential Moving Average series matching length of `values`."""
    if not values:
        return []
    k = 2.0 / (max(1, period) + 1.0)
    out = [float(values[0])]
    prev = out[0]
    for v in values[1:]:
        curr = float(v) * k + prev * (1.0 - k)
        out.append(curr)
        prev = curr
    return out


def sma_series(values: Sequence[float], period: int) -> list[float]:
    """Compute causal Simple Moving Average series."""
    if not values:
        return []
    p = max(1, period)
    out: list[float] = []
    running = 0.0
    for idx, v in enumerate(values):
        fv = float(v)
        running += fv
        if idx >= p:
            running -= float(values[idx - p])
        denom = min(idx + 1, p)
        out.append(running / denom)
    return out


def atr_series(bars: Sequence[OHLCVBar], period: int = 14) -> list[float]:
    """Compute causal Wilder-style ATR series matching length of `bars`."""
    if not bars:
        return []
    trs: list[float] = []
    for i, bar in enumerate(bars):
        if i == 0:
            tr = bar.high - bar.low
        else:
            prev_close = bars[i - 1].close
            tr = max(
                bar.high - bar.low,
                abs(bar.high - prev_close),
                abs(bar.low - prev_close),
            )
        trs.append(max(tr, 1e-6))

    p = max(1, period)
    out: list[float] = []
    atr = trs[0]
    for i, tr in enumerate(trs):
        if i < p:
            atr = sum(trs[: i + 1]) / (i + 1)
        else:
            atr = ((atr * (p - 1)) + tr) / p
        out.append(max(atr, 1e-6))
    return out


def avg_volume(bars: Sequence[OHLCVBar], end_idx: int, window: int = 20) -> float:
    """Return mean volume over the causal window ending just before `end_idx`."""
    if end_idx <= 0:
        return float(bars[0].volume) if bars else 0.0
    start = max(0, end_idx - window)
    slice_vols = [b.volume for b in bars[start:end_idx] if b.volume > 0]
    if not slice_vols:
        return 0.0
    return sum(slice_vols) / len(slice_vols)


def find_swing_highs(
    bars: Sequence[OHLCVBar],
    *,
    left: int = 2,
    right: int = 2,
) -> list[tuple[int, float]]:
    """Return strictly causal swing highs `(index, high)` confirmed by `right` bars."""
    n = len(bars)
    swings: list[tuple[int, float]] = []
    if n < left + right + 1:
        return swings
    for i in range(left, n - right):
        val = bars[i].high
        left_ok = all(val >= bars[j].high for j in range(i - left, i))
        right_ok = all(val > bars[j].high for j in range(i + 1, i + right + 1))
        if left_ok and right_ok:
            swings.append((i, val))
    return swings


def find_swing_lows(
    bars: Sequence[OHLCVBar],
    *,
    left: int = 2,
    right: int = 2,
) -> list[tuple[int, float]]:
    """Return strictly causal swing lows `(index, low)` confirmed by `right` bars."""
    n = len(bars)
    swings: list[tuple[int, float]] = []
    if n < left + right + 1:
        return swings
    for i in range(left, n - right):
        val = bars[i].low
        left_ok = all(val <= bars[j].low for j in range(i - left, i))
        right_ok = all(val < bars[j].low for j in range(i + 1, i + right + 1))
        if left_ok and right_ok:
            swings.append((i, val))
    return swings


def linear_regression_line(points: Sequence[tuple[int, float]]) -> tuple[float, float] | None:
    """Return `(slope, intercept)` for y = slope * x + intercept, or None if degenerate."""
    n = len(points)
    if n < 2:
        return None
    sum_x = sum(p[0] for p in points)
    sum_y = sum(p[1] for p in points)
    sum_xx = sum(p[0] * p[0] for p in points)
    sum_xy = sum(p[0] * p[1] for p in points)
    denom = n * sum_xx - sum_x * sum_x
    if abs(denom) < 1e-12:
        return None
    slope = (n * sum_xy - sum_x * sum_y) / denom
    intercept = (sum_y - slope * sum_x) / n
    return slope, intercept


def has_recent_bullish_fvg(bars: Sequence[OHLCVBar], end_idx: int, lookback: int = 12) -> tuple[float, float] | None:
    """Find most recent bullish 3-candle Fair Value Gap `(low, high)` before `end_idx`."""
    start = max(2, end_idx - lookback)
    for i in range(end_idx - 1, start - 1, -1):
        c1 = bars[i - 2]
        c3 = bars[i]
        if c3.low > c1.high:
            return (c1.high, c3.low)
    return None


def has_recent_bearish_fvg(bars: Sequence[OHLCVBar], end_idx: int, lookback: int = 12) -> tuple[float, float] | None:
    """Find most recent bearish 3-candle Fair Value Gap `(low, high)` before `end_idx`."""
    start = max(2, end_idx - lookback)
    for i in range(end_idx - 1, start - 1, -1):
        c1 = bars[i - 2]
        c3 = bars[i]
        if c3.high < c1.low:
            return (c3.high, c1.low)
    return None
