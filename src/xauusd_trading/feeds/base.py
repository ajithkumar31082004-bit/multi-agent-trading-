"""Unified market feed interface emitting normalized XAU/USD MarketTick events."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class MarketTick(BaseModel):
    """Normalized live XAU/USD tick broadcast to FastAPI WebSockets & dashboard."""

    model_config = ConfigDict(extra="forbid")

    symbol: Literal["XAU/USD"] = "XAU/USD"
    bid: float = Field(..., gt=0.0)
    ask: float = Field(..., gt=0.0)
    spread: float = Field(..., ge=0.0, description="Spread in pips (1 pip = $0.10 on XAU/USD)")
    timestamp: str
    source: Literal["OANDA", "MT5"]


class FeedHealth(BaseModel):
    """Live health telemetry exposed in FastAPI /health and /ws/trading."""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["OANDA", "MT5", "NONE"]
    connected: bool
    last_tick_utc: str | None = None
    last_error: str | None = None
    stale_ticks_dropped: int = 0
    reconnect_count: int = 0


TickCallback = Callable[[MarketTick], None]


class MarketFeedAdapter(Protocol):
    """Contract implemented by OANDA v20 Practice and MT5 Demo market feed adapters."""

    source: Literal["OANDA", "MT5"]

    def health(self) -> FeedHealth: ...

    async def stream_ticks(self) -> AsyncIterator[MarketTick]: ...

    async def close(self) -> None: ...
