"""Default safe paper-trading broker adapter (PAPER_TRADING=True)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from xauusd_trading.brokers.base import (
    BrokerOrderRequest,
    BrokerOrderResult,
    IdempotencyLedger,
)
from xauusd_trading.schemas import TradeAction


class PaperBrokerAdapter:
    """Simulates institutional XAU/USD fills with slippage & idempotency enforcement."""

    provider_name = "paper"
    is_live = False

    def __init__(self, ledger: IdempotencyLedger | None = None) -> None:
        self.ledger = ledger or IdempotencyLedger()

    async def submit_order(self, request: BrokerOrderRequest) -> BrokerOrderResult:
        existing = self.ledger.get(request.idempotency_key)
        if existing is not None:
            return existing.model_copy(
                update={
                    "broker_status": "DUPLICATE_IGNORED",
                    "raw_response": {
                        "message": "Duplicate idempotency key ignored; returning original order.",
                        "original_order_id": existing.broker_order_id,
                    },
                }
            )

        slippage_ok = request.estimated_slippage_pips <= request.max_slippage_pips
        if not slippage_ok:
            result = BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="dry-run",
                broker_order_id=None,
                broker_status="REJECTED",
                fill_price=None,
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=False,
                raw_response={
                    "reason": (
                        f"Estimated slippage {request.estimated_slippage_pips:.2f} pips exceeds "
                        f"max bound {request.max_slippage_pips:.2f} pips."
                    )
                },
            )
            self.ledger.record(request.idempotency_key, result)
            return result

        # Apply simulated adverse slippage (1 pip = $0.10 on XAU/USD)
        slippage_usd = request.estimated_slippage_pips * 0.10
        fill_price = (
            round(request.entry_price + slippage_usd, 2)
            if request.action == TradeAction.BUY
            else round(request.entry_price - slippage_usd, 2)
        )
        order_id = f"PAPER-{uuid.uuid4().hex[:10].upper()}"
        result = BrokerOrderResult(
            broker_provider=self.provider_name,
            mode="dry-run",
            broker_order_id=order_id,
            broker_status="FILLED",
            fill_price=fill_price,
            slippage_pips=request.estimated_slippage_pips,
            slippage_within_bounds=True,
            raw_response={
                "paper_order_id": order_id,
                "symbol": request.symbol,
                "side": request.action.value,
                "lots": request.lot_size,
                "fill_price": fill_price,
                "stop_loss": request.stop_loss,
                "take_profit": request.take_profit,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            },
        )
        self.ledger.record(request.idempotency_key, result)
        return result
