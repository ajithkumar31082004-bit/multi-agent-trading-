"""Broker adapter contract, request/response models, and idempotency store."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from xauusd_trading.schemas import OrderType, TradeAction


class BrokerOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: Literal["XAU/USD"] = "XAU/USD"
    action: TradeAction
    order_type: OrderType = OrderType.MARKET
    lot_size: float = Field(..., gt=0.0)
    entry_price: float = Field(..., gt=0.0)
    stop_loss: float = Field(..., gt=0.0)
    take_profit: float = Field(..., gt=0.0)
    idempotency_key: str
    estimated_slippage_pips: float = Field(default=0.3, ge=0.0)
    max_slippage_pips: float = Field(default=2.0, ge=0.0)


class BrokerOrderResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    broker_provider: str
    mode: Literal["dry-run", "live"]
    broker_order_id: str | None = None
    broker_status: Literal["FILLED", "ACCEPTED", "REJECTED", "NO_TRADE", "DUPLICATE_IGNORED"]
    fill_price: float | None = None
    slippage_pips: float = 0.0
    slippage_within_bounds: bool = True
    raw_response: dict[str, Any] = Field(default_factory=dict)


class IdempotencyLedger:
    """In-memory idempotency cache (swap for Redis/Postgres in multi-worker production)."""

    def __init__(self) -> None:
        self._records: dict[str, BrokerOrderResult] = {}

    def get(self, key: str) -> BrokerOrderResult | None:
        return self._records.get(key)

    def record(self, key: str, result: BrokerOrderResult) -> None:
        self._records[key] = result


class BrokerAdapter(Protocol):
    """Unified execution interface implemented by Paper, MT5, OANDA, and IBKR adapters."""

    provider_name: str
    is_live: bool

    async def submit_order(self, request: BrokerOrderRequest) -> BrokerOrderResult: ...
