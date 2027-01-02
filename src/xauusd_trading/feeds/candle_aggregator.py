"""Live XAU/USD tick-to-candle aggregator and duplicate-guarded candle-close auto-evaluator."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from xauusd_trading.feeds.base import MarketTick
from xauusd_trading.schemas import TradingState, parse_iso_utc
from xauusd_trading.strategies.indicators import atr_series, ema_series
from xauusd_trading.strategies.models import OHLCVBar


def _rsi_last(closes: list[float], period: int = 14) -> float:
    """Return latest causal Wilder RSI value in [0, 100]."""
    if len(closes) < 2:
        return 50.0
    p = max(1, min(period, len(closes) - 1))
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    avg_gain = sum(max(d, 0.0) for d in deltas[:p]) / p
    avg_loss = sum(max(-d, 0.0) for d in deltas[:p]) / p
    for d in deltas[p:]:
        avg_gain = ((avg_gain * (p - 1)) + max(d, 0.0)) / p
        avg_loss = ((avg_loss * (p - 1)) + max(-d, 0.0)) / p
    if avg_loss <= 1e-12:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def floor_utc_bucket(ts_iso: str, interval_minutes: int) -> datetime:
    """Floor an ISO-8601 timestamp to the start of its UTC candle bucket."""
    dt = parse_iso_utc(ts_iso)
    total_minutes = dt.hour * 60 + dt.minute
    floored = (total_minutes // interval_minutes) * interval_minutes
    return dt.replace(hour=floored // 60, minute=floored % 60, second=0, microsecond=0)


def _compute_tf_snapshot(
    timeframe: str,
    bars: list[OHLCVBar],
    spread_pips: float,
) -> dict[str, Any]:
    """Build a valid TimeframeSnapshot dict from live aggregated OHLCV bars."""
    last = bars[-1]
    closes = [b.close for b in bars]
    atr_vals = atr_series(bars, min(14, max(1, len(bars) - 1))) if len(bars) >= 2 else [max(0.5, last.high - last.low)]
    atr_14 = round(max(0.1, atr_vals[-1]), 2)
    ema20 = round(ema_series(closes, min(20, len(closes)))[-1], 2)
    ema50 = round(ema_series(closes, min(50, len(closes)))[-1], 2)
    ema200 = round(ema_series(closes, min(200, len(closes)))[-1], 2)
    rsi_14 = round(max(0.0, min(100.0, _rsi_last(closes, 14))), 2)

    ema12 = ema_series(closes, min(12, len(closes)))
    ema26 = ema_series(closes, min(26, len(closes)))
    macd_series = [a - b for a, b in zip(ema12, ema26)]
    sig_series = ema_series(macd_series, min(9, len(macd_series)))
    macd_line = round(macd_series[-1], 4)
    macd_signal = round(sig_series[-1], 4)
    macd_hist = round(macd_line - macd_signal, 4)

    return {
        "timeframe": timeframe,
        "open": round(last.open, 2),
        "high": round(max(last.high, last.open, last.close), 2),
        "low": round(min(last.low, last.open, last.close), 2),
        "close": round(last.close, 2),
        "volume": round(last.volume, 2),
        "spread": round(max(0.0, spread_pips), 2),
        "atr_14": atr_14,
        "ema_20": ema20,
        "ema_50": ema50,
        "ema_200": ema200,
        "rsi_14": rsi_14,
        "macd_line": macd_line,
        "macd_signal": macd_signal,
        "macd_histogram": macd_hist,
    }


def _resample_bars(bars: list[OHLCVBar], target_minutes: int) -> list[OHLCVBar]:
    """Resample finer bars into coarser UTC buckets (H1/H4/D1)."""
    if not bars:
        return []
    buckets: dict[str, OHLCVBar] = {}
    order: list[str] = []
    for bar in bars:
        b_dt = floor_utc_bucket(bar.timestamp, target_minutes)
        key = b_dt.isoformat()
        if key not in buckets:
            buckets[key] = OHLCVBar(
                timestamp=key,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
            )
            order.append(key)
        else:
            cur = buckets[key]
            buckets[key] = OHLCVBar(
                timestamp=key,
                open=cur.open,
                high=max(cur.high, bar.high),
                low=min(cur.low, bar.low),
                close=bar.close,
                volume=round(cur.volume + bar.volume, 2),
            )
    return [buckets[k] for k in order]


class CandleCloseAggregator:
    """Aggregates live XAU/USD MarketTick events into UTC candles with duplicate-close guard."""

    def __init__(
        self,
        *,
        interval_minutes: int = 15,
        max_closed_bars: int = 240,
        enabled: bool = True,
    ) -> None:
        if interval_minutes <= 0:
            raise ValueError("interval_minutes must be positive")
        self.interval_minutes = int(interval_minutes)
        self.enabled = bool(enabled)
        self.closed_bars: deque[OHLCVBar] = deque(maxlen=max_closed_bars)
        self._open_bar: OHLCVBar | None = None
        self._last_spread_pips: float = 0.0
        self._last_evaluated_candle_ts: str | None = None
        self.evaluations_completed: int = 0
        self.duplicates_skipped: int = 0
        self.in_flight: bool = False
        self.last_eval_status: str | None = None
        self.last_eval_error: str | None = None

    def ingest_tick(self, tick: MarketTick) -> OHLCVBar | None:
        """Fold a live tick into the open UTC candle; return closed bar when bucket rolls."""
        mid = round((tick.bid + tick.ask) / 2.0, 2)
        self._last_spread_pips = tick.spread
        bucket_ts = floor_utc_bucket(tick.timestamp, self.interval_minutes).isoformat()

        if self._open_bar is None:
            self._open_bar = OHLCVBar(
                timestamp=bucket_ts,
                open=mid,
                high=mid,
                low=mid,
                close=mid,
                volume=1.0,
            )
            return None

        if bucket_ts == self._open_bar.timestamp:
            self._open_bar = OHLCVBar(
                timestamp=bucket_ts,
                open=self._open_bar.open,
                high=max(self._open_bar.high, mid),
                low=min(self._open_bar.low, mid),
                close=mid,
                volume=round(self._open_bar.volume + 1.0, 2),
            )
            return None

        # Only close forward-moving buckets (ignore out-of-order late ticks)
        if parse_iso_utc(bucket_ts) < parse_iso_utc(self._open_bar.timestamp):
            return None

        closed = self._open_bar
        self.closed_bars.append(closed)
        self._open_bar = OHLCVBar(
            timestamp=bucket_ts,
            open=mid,
            high=mid,
            low=mid,
            close=mid,
            volume=1.0,
        )
        return closed

    def should_evaluate(self, closed_bar: OHLCVBar) -> bool:
        """Guard against duplicate evaluations on the exact same closed candle timestamp."""
        if not self.enabled:
            return False
        if self._last_evaluated_candle_ts == closed_bar.timestamp:
            self.duplicates_skipped += 1
            return False
        if self.in_flight:
            return False
        self._last_evaluated_candle_ts = closed_bar.timestamp
        return True

    def mark_eval_finished(self, *, status: str | None = None, error: str | None = None) -> None:
        self.in_flight = False
        if status is not None:
            self.last_eval_status = status
        if error is None:
            self.evaluations_completed += 1
            self.last_eval_error = None
        else:
            self.last_eval_error = error[:200]

    def build_trading_state(
        self,
        *,
        closed_bar: OHLCVBar,
        run_id: str,
        equity_usd: float,
        macro_inputs: dict[str, Any] | None = None,
        macro_events: list[dict[str, Any]] | None = None,
    ) -> TradingState:
        """Construct a strict TradingState payload from live aggregated OHLCV bars."""
        bars_m15 = list(self.closed_bars)
        if not bars_m15 or bars_m15[-1].timestamp != closed_bar.timestamp:
            bars_m15.append(closed_bar)
        bars_h1 = _resample_bars(bars_m15, 60) or bars_m15
        bars_h4 = _resample_bars(bars_m15, 240) or bars_h1
        bars_d1 = _resample_bars(bars_m15, 1440) or bars_h4

        # Freshness anchored cleanly to the close timestamp (+ interval)
        close_dt = parse_iso_utc(closed_bar.timestamp) + timedelta(minutes=self.interval_minutes)
        now_iso = datetime.now(timezone.utc).isoformat()
        snap_iso = min(close_dt, parse_iso_utc(now_iso)).isoformat()

        return {
            "run_id": run_id,
            "symbol": "XAU/USD",
            "timestamp_utc": snap_iso,
            "reference_now_utc": now_iso,
            "timeframe_data": {
                "M15": _compute_tf_snapshot("M15", bars_m15, self._last_spread_pips),
                "H1": _compute_tf_snapshot("H1", bars_h1, self._last_spread_pips),
                "H4": _compute_tf_snapshot("H4", bars_h4, self._last_spread_pips),
                "D1": _compute_tf_snapshot("D1", bars_d1, self._last_spread_pips),
            },
            "candle_history": {
                "M15": [b.model_dump(mode="json") for b in bars_m15],
            },
            "macro_events": macro_events or [],
            "macro_inputs": macro_inputs
            or {
                "dxy_level": 104.0,
                "dxy_change_pct": 0.0,
                "us10y_real_yield_pct": 1.9,
                "us10y_change_bps": 0.0,
                "news_headlines": [],
                "geopolitical_alerts": [],
            },
            "account_state": {
                "equity_usd": equity_usd,
                "balance_usd": equity_usd,
                "daily_drawdown_pct": 0.0,
                "open_xauusd_positions": 0,
                "estimated_slippage_pips": 0.3,
            },
        }

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "interval_minutes": self.interval_minutes,
            "open_bucket_ts": self._open_bar.timestamp if self._open_bar else None,
            "closed_bar_count": len(self.closed_bars),
            "last_evaluated_candle_ts": self._last_evaluated_candle_ts,
            "evaluations_completed": self.evaluations_completed,
            "duplicates_skipped": self.duplicates_skipped,
            "in_flight": self.in_flight,
            "last_eval_status": self.last_eval_status,
            "last_eval_error": self.last_eval_error,
        }
