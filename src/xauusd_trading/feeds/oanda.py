"""OANDA v20 Practice streaming pricing adapter for XAU_USD."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import httpx

from xauusd_trading.config import Settings
from xauusd_trading.feeds.base import FeedHealth, MarketTick
from xauusd_trading.schemas import parse_iso_utc


class OandaMarketFeedAdapter:
    """Streams live XAU_USD prices from OANDA v20 pricing stream with backoff & stale-tick drop."""

    source = "OANDA"

    def __init__(
        self,
        settings: Settings,
        *,
        max_tick_age_seconds: float = 5.0,
        max_backoff_seconds: float = 30.0,
    ) -> None:
        self.settings = settings
        self.max_tick_age_seconds = max_tick_age_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self._stop_event = asyncio.Event()
        self._connected = False
        self._last_tick_utc: str | None = None
        self._last_error: str | None = None
        self._stale_ticks_dropped = 0
        self._reconnect_count = 0

        host = (
            "https://stream-fxtrade.oanda.com"
            if settings.oanda_environment == "live" and not settings.paper_trading
            else "https://stream-fxpractice.oanda.com"
        )
        self.stream_url = (
            f"{host}/v3/accounts/{settings.oanda_account_id}/pricing/stream?instruments=XAU_USD"
        )

    def health(self) -> FeedHealth:
        return FeedHealth(
            provider="OANDA",
            connected=self._connected,
            last_tick_utc=self._last_tick_utc,
            last_error=self._last_error,
            stale_ticks_dropped=self._stale_ticks_dropped,
            reconnect_count=self._reconnect_count,
        )

    def parse_stream_line(self, raw_line: str, *, now_utc: datetime | None = None) -> MarketTick | None:
        """Parse one NDJSON line from OANDA pricing stream; return None for heartbeats or stale ticks."""
        line = raw_line.strip()
        if not line:
            return None
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return None

        msg_type = data.get("type")
        if msg_type == "HEARTBEAT":
            return None
        if msg_type != "PRICE" or data.get("instrument") != "XAU_USD":
            return None

        bids = data.get("bids") or []
        asks = data.get("asks") or []
        ts = data.get("time")
        if not bids or not asks or not ts:
            return None

        ref_now = now_utc or datetime.now(timezone.utc)
        tick_dt = parse_iso_utc(ts)
        age_seconds = (ref_now - tick_dt).total_seconds()
        if age_seconds > self.max_tick_age_seconds:
            self._stale_ticks_dropped += 1
            return None

        bid = float(bids[0]["price"])
        ask = float(asks[0]["price"])
        if ask < bid or bid <= 0:
            return None

        # XAU/USD: 1 pip = $0.10
        spread_pips = round((ask - bid) / 0.10, 2)
        self._last_tick_utc = tick_dt.isoformat()
        return MarketTick(
            symbol="XAU/USD",
            bid=round(bid, 2),
            ask=round(ask, 2),
            spread=spread_pips,
            timestamp=tick_dt.isoformat(),
            source="OANDA",
        )

    async def stream_ticks(self) -> AsyncIterator[MarketTick]:
        token = self.settings.oanda_api_token or self.settings.oanda_api_key
        if not token or not self.settings.oanda_account_id:
            self._last_error = "Missing OANDA_API_TOKEN (or OANDA_API_KEY) / OANDA_ACCOUNT_ID."
            return

        headers = {"Authorization": f"Bearer {token}"}
        backoff = 1.0

        while not self._stop_event.is_set():
            try:
                timeout = httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream("GET", self.stream_url, headers=headers) as resp:
                        if resp.status_code != 200:
                            body = await resp.aread()
                            raise RuntimeError(
                                f"OANDA stream HTTP {resp.status_code}: {body.decode('utf-8', 'ignore')[:200]}"
                            )
                        self._connected = True
                        self._last_error = None
                        backoff = 1.0

                        async for line in resp.aiter_lines():
                            if self._stop_event.is_set():
                                break
                            tick = self.parse_stream_line(line)
                            if tick is not None:
                                yield tick
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._connected = False
                self._last_error = f"{type(exc).__name__}: {exc}"
                if self._stop_event.is_set():
                    break
                self._reconnect_count += 1
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except TimeoutError:
                    pass
                backoff = min(self.max_backoff_seconds, backoff * 2.0)

        self._connected = False

    async def close(self) -> None:
        self._stop_event.set()
        self._connected = False
