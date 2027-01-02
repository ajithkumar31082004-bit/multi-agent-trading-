"""Tests for exact Fraction risk sizing, SHA-256 TradeMemoryStore, CircuitBreaker, xAI fallback, and Telegram no-op."""

from __future__ import annotations

import json
import sqlite3
from fractions import Fraction

import httpx
import pytest
from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.llm import MockStructuredLLM, get_structured_llm
from xauusd_trading.memory import GENESIS_HASH, TradeMemoryStore
from xauusd_trading.notifications import TelegramNotifier
from xauusd_trading.risk import (
    DailyCircuitBreaker,
    compute_rational_position_size,
    floor_fraction_to_step,
    to_fraction,
)
from xauusd_trading.schemas import TradeAction
from xauusd_trading.streaming import create_streaming_app


def test_fraction_floor_only_eliminates_float_drift():
    # Classic binary float trap: 0.1 + 0.2 = 0.30000000000000004
    exact_sum = to_fraction("0.1") + to_fraction("0.2")
    assert exact_sum == Fraction(3, 10)
    assert floor_fraction_to_step(Fraction(299, 1000), Fraction(1, 100)) == Fraction(29, 100)

    # Sizing that produces 0.339 lots MUST floor to 0.33 (never round up to 0.34)
    res = compute_rational_position_size(
        action=TradeAction.BUY,
        entry_price="2684.00",
        stop_loss="2681.05",  # $2.95 SL => $295 risk/lot
        take_profit="2695.00",
        equity_usd="10000",
        effective_max_risk_pct="1.0",  # $100 max risk => 100/295 = 0.33898... lots
        min_risk_reward_ratio="2.0",
        contract_size_oz=100,
        lot_step="0.01",
        min_lot_size="0.01",
        max_lot_size="20.0",
    )
    assert res.approved is True
    assert res.outcome == "APPROVED"
    assert res.lot_size == 0.33
    assert res.lot_size_fraction == "33/100"
    assert Fraction(res.risk_pct_fraction) <= Fraction(1, 1)


@pytest.mark.parametrize(
    "action,entry,sl,tp,reason_substr",
    [
        (TradeAction.BUY, "2684.0", None, "2700.0", "Missing"),
        (TradeAction.BUY, "2684.0", "2685.0", "2700.0", "Invalid BUY SL"),
        (TradeAction.SELL, "2684.0", "2682.0", "2660.0", "Invalid SELL SL"),
        (TradeAction.BUY, "2684.0", "2674.0", "2690.0", "R:R ratio"),
        (TradeAction.HOLD, "2684.0", "2674.0", "2704.0", "HOLD"),
    ],
)
def test_fraction_sizing_fails_closed_no_trade(action, entry, sl, tp, reason_substr):
    res = compute_rational_position_size(
        action=action,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        equity_usd="100000",
        effective_max_risk_pct="1.0",
        min_risk_reward_ratio="2.0",
    )
    assert res.approved is False
    assert res.outcome == "NO_TRADE"
    assert res.lot_size == 0.0
    assert any(reason_substr in r for r in res.reasons)


def test_trade_memory_sha256_chain_tamper_detection_and_l2_recall(tmp_path):
    db_file = tmp_path / "memory.sqlite"
    store = TradeMemoryStore(db_file)
    e1 = store.append_event(source="veto_gate_node", event_type="VETO_PASSED", summary="Clean")
    e2 = store.append_event(source="execution_node", event_type="ORDER_FILLED", summary="Filled BUY")
    assert e1["prev_hash"] == GENESIS_HASH
    assert e2["prev_hash"] == e1["entry_hash"]

    store.record_l1_trade(
        symbol="XAU/USD",
        strategy="asian_range_sweep",
        regime="session",
        action="BUY",
        realized_pnl=320.0,
        outcome_weight=1.2,
    )
    store.record_l1_trade(
        symbol="XAU/USD",
        strategy="asian_range_sweep",
        regime="session",
        action="BUY",
        realized_pnl=180.0,
        outcome_weight=1.0,
    )
    store.record_l1_trade(
        symbol="XAU/USD",
        strategy="breakout_patterns",
        regime="ranging",
        action="SELL",
        realized_pnl=-150.0,
        outcome_weight=1.0,
    )

    valid, count, err = store.verify_chain()
    assert valid is True
    assert count == 5
    assert err is None

    recalled = store.recall_patterns(symbol="XAU/USD", limit=5)
    assert len(recalled) == 2
    assert recalled[0]["strategy"] == "asian_range_sweep"
    assert recalled[0]["sample_count"] == 2
    assert recalled[0]["weighted_score"] > recalled[1]["weighted_score"]
    store.close()

    # Tamper directly in SQLite and confirm verify_chain catches it!
    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE audit_chain SET summary = 'TAMPERED' WHERE seq = 2")
    conn.commit()
    conn.close()

    reopened = TradeMemoryStore(db_file)
    valid2, _, err2 = reopened.verify_chain()
    assert valid2 is False
    assert err2 is not None and "tampered" in err2
    reopened.close()


def test_daily_circuit_breaker_trips_and_resets_at_00_utc():
    cb = DailyCircuitBreaker(
        max_daily_loss_pct=3.0,
        max_consecutive_losses=3,
        reference_equity_usd=100_000.0,
        now_utc="2027-01-02T09:00:00Z",
    )
    allowed, reason = cb.check_allowed(now_utc="2027-01-02T09:05:00Z")
    assert allowed is True and reason is None

    cb.record_trade_result(-1500.0, now_utc="2027-01-02T10:00:00Z")
    assert cb.check_allowed(now_utc="2027-01-02T10:01:00Z")[0] is True

    cb.record_trade_result(-1600.0, now_utc="2027-01-02T11:00:00Z")  # 3.1% loss >= 3.0%
    allowed_after, block_reason = cb.check_allowed(now_utc="2027-01-02T12:00:00Z")
    assert allowed_after is False
    assert block_reason is not None and "3.10%" in block_reason

    # 00:00 UTC rollover cleanly resets kill-switch
    allowed_next, reason_next = cb.check_allowed(now_utc="2027-01-03T00:00:01Z")
    assert allowed_next is True and reason_next is None
    assert cb.status(now_utc="2027-01-03T00:00:01Z")["consecutive_losses"] == 0


def test_xai_optional_adapter_falls_back_gracefully_when_key_unset():
    settings = Settings(llm_provider="xai", xai_api_key=None)
    client = get_structured_llm(settings)
    assert isinstance(client, MockStructuredLLM)


async def test_telegram_notifier_noop_when_unset_and_redacts_token():
    noop = TelegramNotifier(bot_token=None, chat_id=None)
    assert noop.enabled is False
    assert await noop.send_message("hello") is False

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"boom {request.url}")

    noisy = TelegramNotifier(
        bot_token="secret-bot-tok-999",
        chat_id="1234",
        transport=httpx.MockTransport(fail_handler),
    )
    assert await noisy.send_message("alert") is False
    assert noisy.last_error is not None
    assert "secret-bot-tok-999" not in noisy.last_error


def test_streaming_memory_verify_endpoint_and_health_fields():
    settings = Settings(paper_trading=True, llm_provider="mock", trade_memory_db_path=":memory:")
    memory = TradeMemoryStore(":memory:")
    app = create_streaming_app(settings, trade_memory=memory)
    client = TestClient(app)

    health = client.get("/health").json()
    assert health["trade_memory"]["audit_chain_length"] == 0
    assert health["circuit_breaker"]["tripped"] is False
    assert health["telegram_notifier"]["enabled"] is False
    assert health["zcash_desk"]["paper_only"] is True

    with client.websocket_connect("/ws/trading") as ws:
        ws.send_text(json.dumps({"type": "subscribe"}))
        snap = json.loads(ws.receive_text())
        assert "zcashDesk" in snap
        assert "circuitBreaker" in snap
        assert "tradeMemory" in snap

    # Verify audit chain endpoint
    client.post("/zcash-desk/simulate-tick", json={"prices": [100.0, 100.16, 99.60]})
    verify = client.get("/memory/verify").json()
    assert verify["valid"] is True
    assert verify["count"] >= 1
