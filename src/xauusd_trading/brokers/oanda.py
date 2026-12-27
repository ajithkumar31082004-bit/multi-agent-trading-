"""OANDA v20 REST execution adapter with idempotency and safety guardrails."""

from __future__ import annotations

import httpx

from xauusd_trading.brokers.base import (
    BrokerOrderRequest,
    BrokerOrderResult,
    IdempotencyLedger,
)
from xauusd_trading.config import Settings
from xauusd_trading.schemas import TradeAction


class OandaBrokerAdapter:
    """Submits XAU_USD bracket orders to OANDA v20 practice/live API."""

    provider_name = "oanda"

    def __init__(self, settings: Settings, ledger: IdempotencyLedger | None = None) -> None:
        self.settings = settings
        self.is_live = not settings.paper_trading
        self.ledger = ledger or IdempotencyLedger()
        host = (
            "https://api-fxtrade.oanda.com"
            if settings.oanda_environment == "live" and self.is_live
            else "https://api-fxpractice.oanda.com"
        )
        self.base_url = host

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
                broker_order_id=f"OANDA-DRY-{request.idempotency_key[-8:].upper()}",
                broker_status="ACCEPTED",
                fill_price=request.entry_price,
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=True,
                raw_response={"message": "PAPER_TRADING=true; OANDA HTTP POST skipped."},
            )
            self.ledger.record(request.idempotency_key, result)
            return result

        if not self.settings.oanda_api_key or not self.settings.oanda_account_id:
            return BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live",
                broker_status="REJECTED",
                raw_response={"reason": "Missing OANDA_API_KEY or OANDA_ACCOUNT_ID."},
            )

        units = int(round(request.lot_size * self.settings.contract_size_oz))
        signed_units = units if request.action == TradeAction.BUY else -units
        body = {
            "order": {
                "instrument": "XAU_USD",
                "units": str(signed_units),
                "type": request.order_type.value,
                "timeInForce": "FOK",
                "positionFill": "DEFAULT",
                "clientExtensions": {"id": request.idempotency_key},
                "stopLossOnFill": {"price": f"{request.stop_loss:.2f}"},
                "takeProfitOnFill": {"price": f"{request.take_profit:.2f}"},
            }
        }
        headers = {
            "Authorization": f"Bearer {self.settings.oanda_api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/v3/accounts/{self.settings.oanda_account_id}/orders"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=body, headers=headers)
            data = resp.json()

        if resp.status_code in (200, 201):
            fill_tx = data.get("orderFillTransaction", {})
            result = BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live",
                broker_order_id=fill_tx.get("id") or data.get("orderCreateTransaction", {}).get("id"),
                broker_status="FILLED" if fill_tx else "ACCEPTED",
                fill_price=float(fill_tx["price"]) if "price" in fill_tx else request.entry_price,
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=True,
                raw_response=data,
            )
        else:
            result = BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live",
                broker_status="REJECTED",
                raw_response={"status_code": resp.status_code, "body": data},
            )
        self.ledger.record(request.idempotency_key, result)
        return result
