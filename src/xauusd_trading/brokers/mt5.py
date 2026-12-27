"""MetaTrader 5 bridge execution adapter with dry-run guard and idempotency."""

from __future__ import annotations

import httpx

from xauusd_trading.brokers.base import (
    BrokerOrderRequest,
    BrokerOrderResult,
    IdempotencyLedger,
)
from xauusd_trading.config import Settings


class MT5BrokerAdapter:
    """Routes XAU/USD orders to a MetaTrader 5 HTTP bridge (for Linux/container deployments)."""

    provider_name = "mt5"

    def __init__(self, settings: Settings, ledger: IdempotencyLedger | None = None) -> None:
        self.settings = settings
        self.is_live = not settings.paper_trading
        self.ledger = ledger or IdempotencyLedger()

    async def submit_order(self, request: BrokerOrderRequest) -> BrokerOrderResult:
        existing = self.ledger.get(request.idempotency_key)
        if existing is not None:
            return existing.model_copy(update={"broker_status": "DUPLICATE_IGNORED"})

        if request.estimated_slippage_pips > request.max_slippage_pips:
            return BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live" if self.is_live else "dry-run",
                broker_status="REJECTED",
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=False,
                raw_response={"reason": "Slippage exceeded configured max_slippage_pips."},
            )

        if not self.is_live:
            result = BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="dry-run",
                broker_order_id=f"MT5-DRY-{request.idempotency_key[-8:].upper()}",
                broker_status="ACCEPTED",
                fill_price=request.entry_price,
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=True,
                raw_response={"message": "PAPER_TRADING=true; MT5 bridge order skipped."},
            )
            self.ledger.record(request.idempotency_key, result)
            return result

        if not self.settings.mt5_bridge_url:
            return BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live",
                broker_status="REJECTED",
                raw_response={"reason": "Missing MT5_BRIDGE_URL for live MT5 execution."},
            )

        payload = {
            "symbol": "XAUUSD",
            "action": request.action.value,
            "volume": request.lot_size,
            "price": request.entry_price,
            "sl": request.stop_loss,
            "tp": request.take_profit,
            "deviation": int(request.max_slippage_pips * 10),
            "comment": request.idempotency_key,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{self.settings.mt5_bridge_url.rstrip('/')}/orders", json=payload)
            data = resp.json()

        ok = resp.status_code in (200, 201)
        result = BrokerOrderResult(
            broker_provider=self.provider_name,
            mode="live",
            broker_order_id=str(data.get("ticket")) if ok and data.get("ticket") else None,
            broker_status="FILLED" if ok else "REJECTED",
            fill_price=float(data.get("fill_price", request.entry_price)) if ok else None,
            slippage_pips=request.estimated_slippage_pips,
            slippage_within_bounds=True,
            raw_response=data,
        )
        self.ledger.record(request.idempotency_key, result)
        return result
