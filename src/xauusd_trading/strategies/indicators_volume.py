"""Module E: Volatility, Volume, Order-Flow Proxy, Mean Reversion & Tier-D Indicators (7 strategies)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from xauusd_trading.strategies.indicators import atr_series, avg_volume, ema_series, sma_series
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    SignalDirection,
    StrategySignal,
)


def _rsi_series(closes: Sequence[float], period: int = 14) -> list[float]:
    if len(closes) < 2:
        return [50.0] * len(closes)
    out = [50.0]
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
        w_g = gains[-period:]
        w_l = losses[-period:]
        avg_g = sum(w_g) / len(w_g)
        avg_l = sum(w_l) / len(w_l)
        if avg_l <= 1e-12:
            out.append(100.0 if avg_g > 0 else 50.0)
        else:
            rs = avg_g / avg_l
            out.append(100.0 - (100.0 / (1.0 + rs)))
    return out


def _stoch_series(bars: Sequence[OHLCVBar], period: int = 14) -> list[float]:
    out: list[float] = []
    for i in range(len(bars)):
        w = bars[max(0, i + 1 - period) : i + 1]
        lo = min(b.low for b in w)
        hi = max(b.high for b in w)
        span = max(hi - lo, 1e-9)
        out.append(((bars[i].close - lo) / span) * 100.0)
    return out


def _macd_hist(closes: Sequence[float]) -> list[float]:
    e12 = ema_series(closes, 12)
    e26 = ema_series(closes, 26)
    macd = [a - b for a, b in zip(e12, e26)]
    sig = ema_series(macd, 9)
    return [m - s for m, s in zip(macd, sig)]


def _std(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mu = sum(values) / len(values)
    return math.sqrt(sum((v - mu) ** 2 for v in values) / len(values))


def _compute_vwap(bars: Sequence[OHLCVBar]) -> float:
    num = sum(((b.high + b.low + b.close) / 3.0) * max(b.volume, 1.0) for b in bars)
    den = sum(max(b.volume, 1.0) for b in bars)
    return num / max(den, 1e-9)


def detect_volatility_squeeze(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Bollinger Band Squeeze (bandwidth compression) + decisive close w/ 9/21 EMA cross."""
    _ = context
    if len(bars) < 22:
        return StrategySignal(
            name="volatility_squeeze",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for Bollinger squeeze.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    sma20 = sma_series(closes, 20)
    e9 = ema_series(closes, 9)
    e21 = ema_series(closes, 21)

    bws: list[float] = []
    for i in range(19, len(closes)):
        sd = _std(closes[i - 19 : i + 1])
        bws.append((4.0 * sd) / max(sma20[i], 1e-6))
    prev_bw = bws[-2] if len(bws) >= 2 else bws[-1]
    median_bw = sorted(bws)[len(bws) // 2]
    sd_now = _std(closes[-20:])
    sd_prev = _std(closes[-21:-1])
    upper_prev = sma20[-2] + 2.0 * sd_prev
    lower_prev = sma20[-2] - 2.0 * sd_prev
    upper = sma20[-1] + 2.0 * sd_now
    lower = sma20[-1] - 2.0 * sd_now
    squeezed = prev_bw <= max(median_bw * 0.92, 0.008)

    levels = {"bb_upper": round(upper, 2), "bb_lower": round(lower, 2), "bandwidth_pct": round(prev_bw * 100, 3), "squeezed": 1.0 if squeezed else 0.0}
    last = bars[-1]
    if squeezed and last.close > upper_prev and e9[-1] >= e21[-1]:
        return StrategySignal(
            name="volatility_squeeze",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="LONG",
            confidence=0.79,
            key_levels=levels,
            reason=f"BB Squeeze expansion LONG > {upper_prev:.2f} with EMA 9>21.",
            enabled=enabled,
            weight=weight,
        )
    if squeezed and last.close < lower_prev and e9[-1] <= e21[-1]:
        return StrategySignal(
            name="volatility_squeeze",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="SHORT",
            confidence=0.79,
            key_levels=levels,
            reason=f"BB Squeeze breakdown SHORT < {lower_prev:.2f} with EMA 9<21.",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="volatility_squeeze",
        category="INDICATORS",
        tier="B",
        regime_fit="breakout",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason=f"BB {'squeeze coiled' if squeezed else 'normal width'} (bw={prev_bw * 100:.2f}%); awaiting close breakout.",
        enabled=enabled,
        weight=weight,
    )


def detect_volume_indicators(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Volume spikes (>= 1.5x avg), VWAP bias, and Volume Profile HVN/LVN."""
    _ = context
    if len(bars) < 10:
        return StrategySignal(
            name="volume_indicators",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for volume/VWAP indicators.",
            enabled=enabled,
            weight=weight,
        )
    last = bars[-1]
    base_vol = avg_volume(bars, len(bars) - 1, window=20)
    vol_ratio = (last.volume / base_vol) if base_vol > 0 else 1.0
    vwap = round(_compute_vwap(bars[-min(len(bars), 48) :]), 2)

    # Approximate HVN (high volume node) & LVN (low volume node)
    lo = min(b.low for b in bars[-min(len(bars), 48) :])
    hi = max(b.high for b in bars[-min(len(bars), 48) :])
    span = max(hi - lo, 1e-6)
    bins = 12
    hist = [0.0] * bins
    for b in bars[-min(len(bars), 48) :]:
        idx = min(bins - 1, max(0, int((((b.high + b.low + b.close) / 3.0) - lo) / span * bins)))
        hist[idx] += max(b.volume, 1.0)
    hvn_idx = max(range(bins), key=lambda i: hist[i])
    lvn_idx = min(range(bins), key=lambda i: hist[i])
    hvn = round(lo + ((hvn_idx + 0.5) / bins) * span, 2)
    lvn = round(lo + ((lvn_idx + 0.5) / bins) * span, 2)

    levels = {"vwap": vwap, "volume_ratio": round(vol_ratio, 2), "hvn": hvn, "lvn": lvn}
    if vol_ratio >= 1.5 and last.close > vwap and last.close > last.open:
        return StrategySignal(
            name="volume_indicators",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="LONG",
            confidence=0.77,
            key_levels=levels,
            reason=f"Bullish volume spike {vol_ratio:.2f}x above VWAP {vwap:.2f} (HVN={hvn:.2f}).",
            enabled=enabled,
            weight=weight,
        )
    if vol_ratio >= 1.5 and last.close < vwap and last.close < last.open:
        return StrategySignal(
            name="volume_indicators",
            category="INDICATORS",
            tier="B",
            regime_fit="breakout",
            direction="SHORT",
            confidence=0.77,
            key_levels=levels,
            reason=f"Bearish volume spike {vol_ratio:.2f}x below VWAP {vwap:.2f} (HVN={hvn:.2f}).",
            enabled=enabled,
            weight=weight,
        )
    direction: SignalDirection = "LONG" if last.close > vwap else ("SHORT" if last.close < vwap else "NEUTRAL")
    return StrategySignal(
        name="volume_indicators",
        category="INDICATORS",
        tier="B",
        regime_fit="breakout",
        direction=direction,
        confidence=0.45 if direction != "NEUTRAL" else 0.0,
        key_levels=levels,
        reason=f"Price {'above' if direction == 'LONG' else 'below'} VWAP {vwap:.2f} (vol={vol_ratio:.2f}x).",
        enabled=enabled,
        weight=weight,
    )


def detect_cvd_orderflow_proxy(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["B"],
    enabled: bool = True,
) -> StrategySignal:
    """Candle-approximated Cumulative Volume Delta (CVD) & CVD-price divergence."""
    _ = context
    if len(bars) < 12:
        return StrategySignal(
            name="cvd_orderflow_proxy",
            category="INDICATORS",
            tier="B",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for CVD order-flow proxy.",
            enabled=enabled,
            weight=weight,
        )
    window = bars[-min(len(bars), 24) :]
    cvd = [0.0]
    for b in window:
        rng = max(b.high - b.low, 1e-6)
        delta_frac = ((b.close - b.open) / rng)
        cvd.append(cvd[-1] + delta_frac * max(b.volume, 1.0))
    cvd = cvd[1:]
    net_delta = cvd[-1] - cvd[-6]
    price_delta = window[-1].close - window[-6].close
    bull_div = price_delta < 0 and net_delta > 0
    bear_div = price_delta > 0 and net_delta < 0

    levels = {"cvd_now": round(cvd[-1], 1), "cvd_delta_5": round(net_delta, 1)}
    if bull_div:
        return StrategySignal(
            name="cvd_orderflow_proxy",
            category="INDICATORS",
            tier="B",
            regime_fit="trending",
            direction="LONG",
            confidence=0.75,
            key_levels=levels,
            reason="Bullish CVD absorption divergence (price down, net delta up).",
            enabled=enabled,
            weight=weight,
        )
    if bear_div:
        return StrategySignal(
            name="cvd_orderflow_proxy",
            category="INDICATORS",
            tier="B",
            regime_fit="trending",
            direction="SHORT",
            confidence=0.75,
            key_levels=levels,
            reason="Bearish CVD exhaustion divergence (price up, net delta down).",
            enabled=enabled,
            weight=weight,
        )
    direction: SignalDirection = "LONG" if net_delta > 0 else ("SHORT" if net_delta < 0 else "NEUTRAL")
    return StrategySignal(
        name="cvd_orderflow_proxy",
        category="INDICATORS",
        tier="B",
        regime_fit="trending",
        direction=direction,
        confidence=0.58 if direction != "NEUTRAL" else 0.0,
        key_levels=levels,
        reason=f"CVD 5-bar net delta {'buying' if direction == 'LONG' else 'selling'} ({net_delta:+.0f}).",
        enabled=enabled,
        weight=weight,
    )


def detect_ma_mean_reversion(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["C"],
    enabled: bool = True,
) -> StrategySignal:
    """Distance from 50/200 EMA in ATR multiples flagging stretched snap-back risk."""
    _ = context
    if len(bars) < 20:
        return StrategySignal(
            name="ma_mean_reversion",
            category="INDICATORS",
            tier="C",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for EMA mean reversion.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    e50 = ema_series(closes, 50)[-1]
    e200 = ema_series(closes, 200)[-1]
    atr = atr_series(bars, 14)[-1]
    last = bars[-1].close
    dist50 = (last - e50) / max(atr, 1e-6)
    dist200 = (last - e200) / max(atr, 1e-6)
    levels = {"ema_50": round(e50, 2), "ema_200": round(e200, 2), "dist_ema50_atr": round(dist50, 2), "dist_ema200_atr": round(dist200, 2)}
    if dist50 >= 2.8:
        return StrategySignal(
            name="ma_mean_reversion",
            category="INDICATORS",
            tier="C",
            regime_fit="ranging",
            direction="SHORT",
            confidence=round(min(0.80, 0.50 + (dist50 - 2.8) * 0.12), 2),
            key_levels=levels,
            reason=f"Overextended +{dist50:.2f} ATR above EMA-50; snap-back risk (avoid chasing longs).",
            enabled=enabled,
            weight=weight,
        )
    if dist50 <= -2.8:
        return StrategySignal(
            name="ma_mean_reversion",
            category="INDICATORS",
            tier="C",
            regime_fit="ranging",
            direction="LONG",
            confidence=round(min(0.80, 0.50 + (abs(dist50) - 2.8) * 0.12), 2),
            key_levels=levels,
            reason=f"Overextended {dist50:.2f} ATR below EMA-50; snap-back risk (avoid chasing shorts).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="ma_mean_reversion",
        category="INDICATORS",
        tier="C",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason=f"Price within normal envelope ({dist50:+.2f} ATR from EMA-50).",
        enabled=enabled,
        weight=weight,
    )


def detect_momentum_trend(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["D"],
    enabled: bool = True,
) -> StrategySignal:
    """Tier D lagging: MACD crossover, MA bias, Parabolic SAR proxy, Supertrend proxy."""
    _ = context
    if len(bars) < 26:
        return StrategySignal(
            name="momentum_trend",
            category="INDICATORS",
            tier="D",
            regime_fit="trending",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for MACD/Supertrend/SAR.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    hist = _macd_hist(closes)
    e20 = ema_series(closes, 20)[-1]
    e50 = ema_series(closes, 50)[-1]
    atr = atr_series(bars, 14)[-1]
    mid = (bars[-1].high + bars[-1].low) / 2.0
    st_up = bars[-1].close > (mid - 2.0 * atr) and bars[-1].close > ema_series(closes, 10)[-1]
    sar_bull = bars[-1].close > min(b.low for b in bars[-5:-1])

    score = (
        (1 if hist[-1] > 0 else -1)
        + (1 if e20 > e50 else -1)
        + (1 if st_up else -1)
        + (1 if sar_bull else -1)
    )
    direction: SignalDirection = "LONG" if score >= 2 else ("SHORT" if score <= -2 else "NEUTRAL")
    return StrategySignal(
        name="momentum_trend",
        category="INDICATORS",
        tier="D",
        regime_fit="trending",
        direction=direction,
        confidence=round(min(0.80, abs(score) / 5.0), 2),
        key_levels={"macd_hist": round(hist[-1], 3), "ema_20": round(e20, 2), "ema_50": round(e50, 2)},
        reason=f"MACD/MA/SAR/Supertrend score={score:+d}/4 (lagging Tier D).",
        enabled=enabled,
        weight=weight,
    )


def detect_oscillators(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["D"],
    enabled: bool = True,
) -> StrategySignal:
    """Tier D lagging: RSI (70/30) and Stochastic overbought/oversold + cross."""
    _ = context
    if len(bars) < 16:
        return StrategySignal(
            name="oscillators",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for RSI/Stochastic.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    rsi = _rsi_series(closes, 14)[-1]
    stoch_k = _stoch_series(bars, 14)
    k_now = stoch_k[-1]
    d_now = sum(stoch_k[-3:]) / min(3, len(stoch_k))
    levels = {"rsi_14": round(rsi, 1), "stoch_k": round(k_now, 1), "stoch_d": round(d_now, 1)}

    if rsi <= 32.0 or (k_now <= 25.0 and k_now > d_now):
        return StrategySignal(
            name="oscillators",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="LONG",
            confidence=0.65,
            key_levels=levels,
            reason=f"Oversold RSI={rsi:.1f}, Stoch K/D={k_now:.1f}/{d_now:.1f} (Tier D).",
            enabled=enabled,
            weight=weight,
        )
    if rsi >= 68.0 or (k_now >= 75.0 and k_now < d_now):
        return StrategySignal(
            name="oscillators",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="SHORT",
            confidence=0.65,
            key_levels=levels,
            reason=f"Overbought RSI={rsi:.1f}, Stoch K/D={k_now:.1f}/{d_now:.1f} (Tier D).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="oscillators",
        category="INDICATORS",
        tier="D",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason=f"Neutral oscillators RSI={rsi:.1f}, Stoch={k_now:.1f}.",
        enabled=enabled,
        weight=weight,
    )


def detect_divergences(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    weight: float = DEFAULT_TIER_WEIGHTS["D"],
    enabled: bool = True,
) -> StrategySignal:
    """Tier D lagging: Regular bullish/bearish divergence across RSI, MACD, and Stochastic."""
    _ = context
    if len(bars) < 26:
        return StrategySignal(
            name="divergences",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="NEUTRAL",
            confidence=0.0,
            key_levels={},
            reason="Insufficient bars for RSI/MACD/Stoch divergences.",
            enabled=enabled,
            weight=weight,
        )
    closes = [b.close for b in bars]
    rsi = _rsi_series(closes, 14)
    hist = _macd_hist(closes)
    stoch = _stoch_series(bars, 14)

    lo1_i = min(range(len(bars) - 22, len(bars) - 8), key=lambda i: bars[i].low)
    lo2_i = min(range(len(bars) - 8, len(bars)), key=lambda i: bars[i].low)
    hi1_i = max(range(len(bars) - 22, len(bars) - 8), key=lambda i: bars[i].high)
    hi2_i = max(range(len(bars) - 8, len(bars)), key=lambda i: bars[i].high)

    bull_hits = 0
    if bars[lo2_i].low < bars[lo1_i].low:
        if rsi[lo2_i] > rsi[lo1_i] + 1.5:
            bull_hits += 1
        if hist[lo2_i] > hist[lo1_i]:
            bull_hits += 1
        if stoch[lo2_i] > stoch[lo1_i] + 2.0:
            bull_hits += 1

    bear_hits = 0
    if bars[hi2_i].high > bars[hi1_i].high:
        if rsi[hi2_i] < rsi[hi1_i] - 1.5:
            bear_hits += 1
        if hist[hi2_i] < hist[hi1_i]:
            bear_hits += 1
        if stoch[hi2_i] < stoch[hi1_i] - 2.0:
            bear_hits += 1

    levels = {"rsi_now": round(rsi[-1], 1), "bull_div_hits": float(bull_hits), "bear_div_hits": float(bear_hits)}
    if bull_hits >= 2 and bull_hits > bear_hits:
        return StrategySignal(
            name="divergences",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="LONG",
            confidence=round(0.45 + 0.12 * bull_hits, 2),
            key_levels=levels,
            reason=f"Regular bullish divergence ({bull_hits}/3 indicators, Tier D).",
            enabled=enabled,
            weight=weight,
        )
    if bear_hits >= 2 and bear_hits > bull_hits:
        return StrategySignal(
            name="divergences",
            category="INDICATORS",
            tier="D",
            regime_fit="ranging",
            direction="SHORT",
            confidence=round(0.45 + 0.12 * bear_hits, 2),
            key_levels=levels,
            reason=f"Regular bearish divergence ({bear_hits}/3 indicators, Tier D).",
            enabled=enabled,
            weight=weight,
        )
    return StrategySignal(
        name="divergences",
        category="INDICATORS",
        tier="D",
        regime_fit="ranging",
        direction="NEUTRAL",
        confidence=0.0,
        key_levels=levels,
        reason="No multi-indicator regular divergence detected.",
        enabled=enabled,
        weight=weight,
    )
