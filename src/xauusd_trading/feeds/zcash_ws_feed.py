"""Public 24/7 ZEC/USDT WebSocket feed adapter (zero API keys required).

Supports automatic failover across public streams:
1. Binance Vision Spot (`wss://data-stream.binance.vision/ws/zecusdt@ticker`)
2. Bybit Linear Perp (`wss://stream.bybit.com/v5/public/linear`)
3. OKX Public v5 (`wss://ws.okx.com/ws/v5/public`, port 443)

Includes exponential backoff reconnect (1s -> 2s -> 4s -> max 30s), stale tick filtering,
and emit throttling so high-frequency crypto ticks never overload EC2 RAM or WS clients.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Literal

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

ZcashProviderName = Literal["binance_vision", "bybit", "okx"]


class ZcashTick(BaseModel):
    """Normalized public ZEC/USDT mark tick."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = "ZEC/USDT"
    price: float
    timestamp: str
    source: ZcashProviderName


class ZcashFeedHealth(BaseModel):
    """Live health telemetry for the public ZEC/USDT feed."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    provider: str = "NONE"
    connected: bool = False
    last_price: float | None = None
    last_tick_utc: str | None = None
    ticks_received: int = 0
    ticks_emitted: int = 0
    stale_ticks_dropped: int = 0
    reconnect_count: int = 0
    last_error: str | None = None


def _iso_from_ms(ms: int | float | str | None) -> str:
    if ms is None:
        return datetime.now(timezone.utc).isoformat()
    try:
        ts_sec = float(ms) / 1000.0
        return datetime.fromtimestamp(ts_sec, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc).isoformat()


def _is_stale(ts_iso: str, max_age_seconds: float, *, now_dt: datetime | None = None) -> bool:
    if max_age_seconds <= 0:
        return False
    now = now_dt or datetime.now(timezone.utc)
    normalized = ts_iso[:-1] + "+00:00" if ts_iso.endswith("Z") else ts_iso
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (now - dt.astimezone(timezone.utc)).total_seconds() > max_age_seconds
    except ValueError:
        return True


def _okx_inst_id(symbol: str) -> str:
    clean = symbol.upper().replace("/", "").replace("-", "")
    if clean.endswith("USDT") and len(clean) > 4:
        return f"{clean[:-4]}-USDT"
    return "ZEC-USDT"


def parse_binance_ticker(raw: str) -> ZcashTick | None:
    """Parse Binance Vision `@ticker` JSON payload into normalized ZcashTick."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    raw_price = data.get("c")
    if raw_price is None:
        return None
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    return ZcashTick(
        symbol="ZEC/USDT",
        price=round(price, 4),
        timestamp=_iso_from_ms(data.get("E")),
        source="binance_vision",
    )


def parse_bybit_ticker(raw: str) -> ZcashTick | None:
    """Parse Bybit linear `tickers.ZECUSDT` JSON payload into normalized ZcashTick."""
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(msg, dict) or not str(msg.get("topic", "")).startswith("tickers."):
        return None
    payload = msg.get("data")
    if isinstance(payload, list):
        payload = payload[0] if payload else None
    if not isinstance(payload, dict):
        return None
    raw_price = payload.get("lastPrice") or payload.get("markPrice")
    if raw_price is None:
        return None
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    return ZcashTick(
        symbol="ZEC/USDT",
        price=round(price, 4),
        timestamp=_iso_from_ms(msg.get("ts")),
        source="bybit",
    )


def parse_okx_ticker(raw: str) -> ZcashTick | None:
    """Parse OKX v5 public `tickers` JSON payload into normalized ZcashTick."""
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(msg, dict) or "event" in msg:
        return None
    rows = msg.get("data")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    raw_price = row.get("last")
    if raw_price is None:
        return None
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    return ZcashTick(
        symbol="ZEC/USDT",
        price=round(price, 4),
        timestamp=_iso_from_ms(row.get("ts")),
        source="okx",
    )


def build_provider_spec(provider: ZcashProviderName, symbol: str) -> tuple[str, dict[str, Any] | None]:
    """Return (websocket_url, optional_subscribe_payload) for a public provider."""
    sym_clean = symbol.upper().replace("/", "").replace("-", "")
    if provider == "binance_vision":
        return f"wss://data-stream.binance.vision/ws/{sym_clean.lower()}@ticker", None
    if provider == "bybit":
        return (
            "wss://stream.bybit.com/v5/public/linear",
            {"op": "subscribe", "args": [f"tickers.{sym_clean}"]},
        )
    if provider == "okx":
        return (
            "wss://ws.okx.com/ws/v5/public",
            {"op": "subscribe", "args": [{"channel": "tickers", "instId": _okx_inst_id(symbol)}]},
        )
    raise ValueError(f"Unsupported ZEC provider: {provider}")


def parse_provider_message(provider: ZcashProviderName, raw: str) -> ZcashTick | None:
    if provider == "binance_vision":
        return parse_binance_ticker(raw)
    if provider == "bybit":
        return parse_bybit_ticker(raw)
    return parse_okx_ticker(raw)


class ZcashPublicWsFeed:
    """Resilient 24/7 public ZEC/USDT WebSocket stream with failover and exponential backoff."""

    def __init__(
        self,
        *,
        provider: str = "auto",
        symbol: str = "ZECUSDT",
        min_emit_interval_seconds: float = 1.0,
        stale_tick_seconds: float = 30.0,
        max_backoff_seconds: float = 30.0,
        enabled: bool = True,
    ) -> None:
        self.enabled = enabled and provider.lower() != "none"
        self.symbol = symbol
        self.min_emit_interval_seconds = max(0.1, float(min_emit_interval_seconds))
        self.stale_tick_seconds = max(1.0, float(stale_tick_seconds))
        self.max_backoff_seconds = max(1.0, float(max_backoff_seconds))
        self._closed = False
        self._last_emit_mono = 0.0

        p = provider.lower().strip()
        if p in {"binance", "binance_vision"}:
            self._providers: list[ZcashProviderName] = ["binance_vision"]
        elif p == "bybit":
            self._providers = ["bybit"]
        elif p == "okx":
            self._providers = ["okx"]
        else:
            # Auto failover order (verified Binance Vision + Bybit + OKX port 443)
            self._providers = ["binance_vision", "bybit", "okx"]

        self._provider_idx = 0
        self._health = ZcashFeedHealth(
            enabled=self.enabled,
            provider=self._providers[0].upper() if self.enabled else "NONE",
        )

    def health(self) -> ZcashFeedHealth:
        return self._health.model_copy()

    async def close(self) -> None:
        self._closed = True
        self._health = self._health.model_copy(update={"connected": False})

    async def stream_ticks(self) -> AsyncIterator[ZcashTick]:
        """Yield throttled, normalized ZEC/USDT ticks continuously until closed."""
        if not self.enabled:
            return

        import websockets

        backoff = 1.0
        while not self._closed:
            provider = self._providers[self._provider_idx % len(self._providers)]
            url, sub_payload = build_provider_spec(provider, self.symbol)
            self._health = self._health.model_copy(update={"provider": provider.upper()})

            try:
                async with websockets.connect(
                    url,
                    open_timeout=10,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=5,
                ) as ws:
                    if sub_payload is not None:
                        await ws.send(json.dumps(sub_payload))
                    self._health = self._health.model_copy(
                        update={"connected": True, "provider": provider.upper(), "last_error": None}
                    )
                    backoff = 1.0
                    logger.info("ZEC/USDT public WS connected: %s (%s)", provider, self.symbol)

                    while not self._closed:
                        raw = await asyncio.wait_for(ws.recv(), timeout=35.0)
                        if not isinstance(raw, str):
                            continue
                        tick = parse_provider_message(provider, raw)
                        if tick is None:
                            continue
                        self._health = self._health.model_copy(
                            update={
                                "ticks_received": self._health.ticks_received + 1,
                                "last_price": tick.price,
                                "last_tick_utc": tick.timestamp,
                            }
                        )
                        if _is_stale(tick.timestamp, self.stale_tick_seconds):
                            self._health = self._health.model_copy(
                                update={"stale_ticks_dropped": self._health.stale_ticks_dropped + 1}
                            )
                            continue

                        now_mono = time.monotonic()
                        if (now_mono - self._last_emit_mono) < self.min_emit_interval_seconds:
                            continue
                        self._last_emit_mono = now_mono
                        self._health = self._health.model_copy(
                            update={"ticks_emitted": self._health.ticks_emitted + 1}
                        )
                        yield tick
            except asyncio.CancelledError:
                self._health = self._health.model_copy(update={"connected": False})
                raise
            except Exception as exc:
                self._health = self._health.model_copy(
                    update={
                        "connected": False,
                        "reconnect_count": self._health.reconnect_count + 1,
                        "last_error": f"{provider}: {type(exc).__name__}: {str(exc)[:180]}",
                    }
                )
                logger.warning(
                    "ZEC/USDT public WS (%s) dropped (%s). Rotating provider in %.1fs...",
                    provider,
                    type(exc).__name__,
                    backoff,
                )
                self._provider_idx += 1
                if self._closed:
                    break
                await asyncio.sleep(backoff)
                backoff = min(self.max_backoff_seconds, backoff * 2.0)
