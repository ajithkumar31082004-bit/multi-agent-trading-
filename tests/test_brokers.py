"""Unit tests for BrokerAdapter implementations (Paper, OANDA, MT5, IBKR)."""

from __future__ import annotations

from xauusd_trading.brokers import (
    IBKRBrokerAdapter,
    MT5BrokerAdapter,
    OandaBrokerAdapter,
    PaperBrokerAdapter,
)
from xauusd_trading.brokers.base import BrokerOrderRequest
from xauusd_trading.config import Settings
from xauusd_trading.schemas import OrderType, TradeAction


def _sample_req(slippage: float = 0.4, key: str = "xau-test-1") -> BrokerOrderRequest:
    return BrokerOrderRequest(
        symbol="XAU/USD",
        action=TradeAction.BUY,
        order_type=OrderType.MARKET,
        lot_size=0.50,
        entry_price=2684.40,
        stop_loss=2676.00,
        take_profit=2705.00,
        idempotency_key=key,
        estimated_slippage_pips=slippage,
        max_slippage_pips=2.0,
    )


async def test_paper_broker_fill_and_idempotency():
    broker = PaperBrokerAdapter()
    r1 = await broker.submit_order(_sample_req())
    assert r1.broker_status == "FILLED"
    assert r1.mode == "dry-run"
    assert r1.fill_price == 2684.44  # adverse +0.4 pips (+$0.04)

    r2 = await broker.submit_order(_sample_req())
    assert r2.broker_status == "DUPLICATE_IGNORED"
    assert r2.broker_order_id == r1.broker_order_id


async def test_paper_broker_rejects_excessive_slippage():
    broker = PaperBrokerAdapter()
    r = await broker.submit_order(_sample_req(slippage=3.5, key="xau-slip"))
    assert r.broker_status == "REJECTED"
    assert r.slippage_within_bounds is False


async def test_other_brokers_default_to_dry_run():
    cfg = Settings(paper_trading=True)
    for cls in (OandaBrokerAdapter, MT5BrokerAdapter, IBKRBrokerAdapter):
        res = await cls(cfg).submit_order(_sample_req(key=f"dry-{cls.__name__}"))
        assert res.mode == "dry-run"
        assert res.broker_status == "ACCEPTED"
