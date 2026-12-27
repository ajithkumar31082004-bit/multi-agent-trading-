"""Interactive Brokers (TWS / IB Gateway) execution adapter scaffold."""

from __future__ import annotations

from xauusd_trading.brokers.base import (
    BrokerOrderRequest,
    BrokerOrderResult,
    IdempotencyLedger,
)
from xauusd_trading.config import Settings


class IBKRBrokerAdapter:
    """Adapter for Interactive Brokers Spot Gold (XAUUSD CMDTY) bracket orders.

    Uses dry-run simulation when PAPER_TRADING=true. Live execution requires
    installing `ib_insync` and running TWS / IB Gateway at IBKR_HOST:IBKR_PORT.
    """

    provider_name = "ibkr"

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
                broker_order_id=f"IBKR-DRY-{request.idempotency_key[-8:].upper()}",
                broker_status="ACCEPTED",
                fill_price=request.entry_price,
                slippage_pips=request.estimated_slippage_pips,
                slippage_within_bounds=True,
                raw_response={
                    "message": "PAPER_TRADING=true; IBKR TWS bracket order skipped.",
                    "endpoint": f"{self.settings.ibkr_host}:{self.settings.ibkr_port}",
                },
            )
            self.ledger.record(request.idempotency_key, result)
            return result

        try:
            import ib_insync  # type: ignore[import-not-found]
        except ImportError:
            return BrokerOrderResult(
                broker_provider=self.provider_name,
                mode="live",
                broker_status="REJECTED",
                raw_response={"reason": "Install `ib_insync` package to enable live IBKR execution."},
            )

        # Live integration hook (requires active TWS/Gateway session)
        del ib_insync
        return BrokerOrderResult(
            broker_provider=self.provider_name,
            mode="live",
            broker_status="REJECTED",
            raw_response={
                "reason": (
                    f"Connect live TWS/IB Gateway at {self.settings.ibkr_host}:{self.settings.ibkr_port} "
                    f"(clientId={self.settings.ibkr_client_id}) before enabling live IBKR routing."
                )
            },
        )
