"""MetaTrader 5 Demo market feed adapter (Windows/wine host bridge)."""

from __future__ import annotations

import asyncio
import signal
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from xauusd_trading.config import Settings
from xauusd_trading.feeds.base import FeedHealth, MarketTick


class MT5MarketFeedAdapter:
    """Polls `MetaTrader5.symbol_info_tick("XAUUSD")` at a configurable interval (default 250ms).

    Cleanly shuts down on SIGINT/SIGTERM and gracefully reports missing MT5 runtime on Linux.
    """

    source = "MT5"

    def __init__(
        self,
        settings: Settings,
        *,
        symbol: str = "XAUUSD",
        poll_interval_ms: int | None = None,
        mt5_module: Any | None = None,
    ) -> None:
        self.settings = settings
        self.symbol = symbol
        self.poll_interval_ms = poll_interval_ms or settings.mt5_poll_interval_ms
        self._mt5 = mt5_module
        self._stop_event = asyncio.Event()
        self._connected = False
        self._last_tick_utc: str | None = None
        self._last_error: str | None = None
        self._stale_ticks_dropped = 0
        self._reconnect_count = 0

    def health(self) -> FeedHealth:
        return FeedHealth(
            provider="MT5",
            connected=self._connected,
            last_tick_utc=self._last_tick_utc,
            last_error=self._last_error,
            stale_ticks_dropped=self._stale_ticks_dropped,
            reconnect_count=self._reconnect_count,
        )

    def _register_signal_handlers(self) -> None:
        try:
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, self._stop_event.set)
                except NotImplementedError:
                    # Windows event loops may not support add_signal_handler
                    pass
        except RuntimeError:
            pass

    def _load_and_initialize_mt5(self) -> Any:
        if self._mt5 is None:
            import MetaTrader5 as mt5  # type: ignore[import-not-found]

            self._mt5 = mt5

        kwargs: dict[str, Any] = {}
        if self.settings.mt5_path:
            kwargs["path"] = self.settings.mt5_path
        if self.settings.mt5_login:
            kwargs["login"] = int(self.settings.mt5_login)
        if self.settings.mt5_password:
            kwargs["password"] = self.settings.mt5_password
        if self.settings.mt5_server:
            kwargs["server"] = self.settings.mt5_server

        if not self._mt5.initialize(**kwargs):
            raise RuntimeError(f"MT5 initialize() failed: {self._mt5.last_error()}")
        if not self._mt5.symbol_select(self.symbol, True):
            raise RuntimeError(f"MT5 symbol_select('{self.symbol}') failed.")
        return self._mt5

    def normalize_tick(self, raw_tick: Any) -> MarketTick | None:
        if raw_tick is None:
            return None
        bid = float(getattr(raw_tick, "bid", 0.0))
        ask = float(getattr(raw_tick, "ask", 0.0))
        if bid <= 0 or ask < bid:
            return None
        ts_epoch = float(getattr(raw_tick, "time", 0.0))
        tick_dt = (
            datetime.fromtimestamp(ts_epoch, tz=timezone.utc)
            if ts_epoch > 0
            else datetime.now(timezone.utc)
        )
        spread_pips = round((ask - bid) / 0.10, 2)
        self._last_tick_utc = tick_dt.isoformat()
        return MarketTick(
            symbol="XAU/USD",
            bid=round(bid, 2),
            ask=round(ask, 2),
            spread=spread_pips,
            timestamp=tick_dt.isoformat(),
            source="MT5",
        )

    async def stream_ticks(self) -> AsyncIterator[MarketTick]:
        self._register_signal_handlers()
        try:
            mt5 = self._load_and_initialize_mt5()
            self._connected = True
            self._last_error = None
        except Exception as exc:
            self._connected = False
            self._last_error = f"{type(exc).__name__}: {exc}"
            return

        last_signature: tuple[float, float, str] | None = None
        interval_s = max(0.05, self.poll_interval_ms / 1000.0)

        try:
            while not self._stop_event.is_set():
                raw = await asyncio.to_thread(mt5.symbol_info_tick, self.symbol)
                tick = self.normalize_tick(raw)
                if tick is not None:
                    sig = (tick.bid, tick.ask, tick.timestamp)
                    if sig != last_signature:
                        last_signature = sig
                        yield tick
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=interval_s)
                except TimeoutError:
                    pass
        finally:
            await self.close()

    async def close(self) -> None:
        self._stop_event.set()
        if self._mt5 is not None and self._connected:
            try:
                await asyncio.to_thread(self._mt5.shutdown)
            except Exception:
                pass
        self._connected = False
