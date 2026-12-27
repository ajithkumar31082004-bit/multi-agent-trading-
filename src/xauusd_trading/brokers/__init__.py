"""Broker adapter factory respecting PAPER_TRADING safety toggle."""

from __future__ import annotations

from xauusd_trading.brokers.base import BrokerAdapter, IdempotencyLedger
from xauusd_trading.brokers.ibkr import IBKRBrokerAdapter
from xauusd_trading.brokers.mt5 import MT5BrokerAdapter
from xauusd_trading.brokers.oanda import OandaBrokerAdapter
from xauusd_trading.brokers.paper import PaperBrokerAdapter
from xauusd_trading.config import Settings, get_settings


def get_broker_adapter(
    settings: Settings | None = None,
    ledger: IdempotencyLedger | None = None,
) -> BrokerAdapter:
    """Return configured broker adapter; defaults safely to PaperBrokerAdapter."""
    cfg = settings or get_settings()
    if cfg.paper_trading and cfg.broker_provider == "paper":
        return PaperBrokerAdapter(ledger=ledger)
    if cfg.broker_provider == "oanda":
        return OandaBrokerAdapter(cfg, ledger=ledger)
    if cfg.broker_provider == "mt5":
        return MT5BrokerAdapter(cfg, ledger=ledger)
    if cfg.broker_provider == "ibkr":
        return IBKRBrokerAdapter(cfg, ledger=ledger)
    return PaperBrokerAdapter(ledger=ledger)


__all__ = [
    "BrokerAdapter",
    "IdempotencyLedger",
    "PaperBrokerAdapter",
    "OandaBrokerAdapter",
    "MT5BrokerAdapter",
    "IBKRBrokerAdapter",
    "get_broker_adapter",
]
