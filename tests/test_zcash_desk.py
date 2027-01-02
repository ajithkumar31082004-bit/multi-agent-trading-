"""Unit & integration tests for the isolated 8-leg Zcash (ZEC) 75x paper-trading desk."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.memory import TradeMemoryStore
from xauusd_trading.notifications import TelegramNotifier
from xauusd_trading.streaming import create_streaming_app
from xauusd_trading.zcash_desk import ZCASH_ROSTER, ZcashPyramidDesk


def test_roster_and_hard_paper_only_enforcement():
    assert list(ZCASH_ROSTER) == [
        "Analyst",
        "Trader",
        "Risk",
        "Broker",
        "Quant",
        "Research",
        "Assistant",
        "Boss",
    ]
    with pytest.raises(ValueError, match="PAPER_ONLY"):
        ZcashPyramidDesk(paper_only=False)


def test_turn_trigger_entry_long_and_short_at_75x():
    # Zero friction to assert exact equity & notional math
    desk_long = ZcashPyramidDesk(
        start_equity=80.0,
        leverage=75,
        enable_taker_fee=False,
        enable_slippage=False,
    )
    desk_long.process_tick(100.0)
    # 0.154% move should NOT trigger
    out_wait = desk_long.process_tick(100.154)
    assert out_wait.opened_legs == []
    # 0.155% turn triggers Leg 1 Analyst LONG with 100% of $80 equity at 75x ($6,000 notional)
    out_long = desk_long.process_tick(100.155)
    assert len(out_long.opened_legs) == 1
    leg = out_long.opened_legs[0]
    assert leg["role"] == "Analyst"
    assert leg["direction"] == "LONG"
    assert leg["margin_usd"] == pytest.approx(80.0)
    assert leg["notional_usd"] == pytest.approx(6000.0)

    desk_short = ZcashPyramidDesk(
        start_equity=80.0,
        leverage=75,
        enable_taker_fee=False,
        enable_slippage=False,
    )
    desk_short.process_tick(100.0)
    out_short = desk_short.process_tick(99.845)
    assert len(out_short.opened_legs) == 1
    assert out_short.opened_legs[0]["role"] == "Analyst"
    assert out_short.opened_legs[0]["direction"] == "SHORT"
    assert out_short.opened_legs[0]["notional_usd"] == pytest.approx(6000.0)


def test_pyramiding_all_8_legs_and_boss_stops_for_day():
    desk = ZcashPyramidDesk(
        start_equity=80.0,
        leverage=75,
        enable_taker_fee=False,
        enable_slippage=False,
        now_utc="2027-01-02T10:00:00Z",
    )
    p = 100.0
    desk.process_tick(p, timestamp_utc="2027-01-02T10:00:00Z")
    # Trigger Leg 1 Analyst LONG
    p = 100.0 * (1 + 0.00155)
    desk.process_tick(p, timestamp_utc="2027-01-02T10:01:00Z")
    assert len(desk.open_legs) == 1

    # Add Legs 2..8 sequentially at +0.274% steps using accumulated unrealized profit
    for expected_idx in range(1, 8):
        p = desk.open_legs[-1].trigger_price * (1 + 0.002741)
        out = desk.process_tick(p, timestamp_utc=f"2027-01-02T10:0{expected_idx + 1}:00Z")
        assert len(out.opened_legs) == 1
        assert out.opened_legs[0]["role"] == ZCASH_ROSTER[expected_idx]
        assert out.opened_legs[0]["margin_usd"] > 0

    assert len(desk.open_legs) == 8
    assert desk.open_legs[-1].role == "Boss"

    # Slip 0.543% from best price -> multi-leg trailing stop closes ALL 8 legs & stops for day
    best = desk.best_price
    assert best is not None
    exit_price = best * (1 - 0.0055)
    close_out = desk.process_tick(exit_price, timestamp_utc="2027-01-02T10:15:00Z")
    assert len(close_out.closed_legs) == 8
    assert close_out.stopped_for_day is True
    assert desk.stopped_for_day is True

    # New setups ignored on same UTC day
    ignored = desk.process_tick(exit_price * 1.02, timestamp_utc="2027-01-02T11:00:00Z")
    assert ignored.opened_legs == []
    assert ignored.stopped_for_day is True

    # Clean reset on next UTC day (00:00 UTC rollover)
    next_day = desk.process_tick(100.0, timestamp_utc="2027-01-03T00:01:00Z")
    assert next_day.stopped_for_day is False
    assert desk.staff_status["Analyst"] == "IDLE"


def test_single_leg_stop_vs_multi_leg_trail_stop():
    # Single-leg stop triggers at 0.465% against entry/best
    d1 = ZcashPyramidDesk(enable_taker_fee=False, enable_slippage=False)
    d1.process_tick(100.0)
    d1.process_tick(100.16)  # Leg 1 open
    assert len(d1.open_legs) == 1
    # -0.40% should stay open
    d1.process_tick(100.16 * (1 - 0.0040))
    assert len(d1.open_legs) == 1
    # -0.47% exits single leg
    out1 = d1.process_tick(100.16 * (1 - 0.0047))
    assert len(out1.closed_legs) == 1
    assert len(out1.fired_events) == 1
    assert d1.staff_status["Analyst"] == "FIRED"

    # Multi-leg trail stop holds at -0.47% (wider than 0.465%) and exits at -0.543%
    d2 = ZcashPyramidDesk(enable_taker_fee=False, enable_slippage=False)
    d2.process_tick(100.0)
    p1 = 100.16
    d2.process_tick(p1)  # Leg 1
    p2 = p1 * 1.00275
    d2.process_tick(p2)  # Leg 2
    assert len(d2.open_legs) == 2
    # Slip -0.48% from best: MUST stay open because multi-leg trail is 0.543%
    d2.process_tick(p2 * (1 - 0.0048))
    assert len(d2.open_legs) == 2
    # Slip -0.55% from best: MUST close ALL legs
    out2 = d2.process_tick(p2 * (1 - 0.0055))
    assert len(out2.closed_legs) == 2
    assert len(d2.open_legs) == 0


def test_fee_and_slippage_accounting_transparent():
    desk = ZcashPyramidDesk(
        start_equity=80.0,
        leverage=75,
        enable_taker_fee=True,
        taker_fee_pct=0.05,
        enable_slippage=True,
        slippage_pct=0.02,
    )
    desk.process_tick(50.0)
    desk.process_tick(50.08)  # 0.16% turn triggers Leg 1
    assert desk.total_fees_usd > 0
    assert desk.total_slippage_usd > 0
    assert desk.equity < 80.0  # Entry fee deducted immediately


def test_desk_member_fired_emits_ws_event_and_telegram_alert():
    sent_messages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sent_messages.append(body["text"])
        return httpx.Response(200, json={"ok": True})

    notifier = TelegramNotifier(
        bot_token="123456:fake-test-token",
        chat_id="999999",
        transport=httpx.MockTransport(handler),
    )
    settings = Settings(paper_trading=True, llm_provider="mock", trade_memory_db_path=":memory:")
    memory = TradeMemoryStore(":memory:")
    app = create_streaming_app(settings, telegram_notifier=notifier, trade_memory=memory)
    client = TestClient(app)

    status_resp = client.get("/zcash-desk/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["paperOnly"] is True
    assert status_resp.json()["startEquity"] == 80.0

    with client.websocket_connect("/ws/trading") as ws:
        ws.send_text(json.dumps({"type": "subscribe"}))
        snap = json.loads(ws.receive_text())
        assert "zcashDesk" in snap

        sim_resp = client.post(
            "/zcash-desk/simulate-tick",
            json={"prices": [100.0, 100.16, 99.60]},
        )
        assert sim_resp.status_code == 200
        frames = [json.loads(ws.receive_text()) for _ in range(3)]
        fired_frame = next(f for f in frames if f["type"] == "desk_member_fired")
        assert fired_frame["event"]["role"] == "Analyst"
        assert "FIRED: Analyst lost their job on ZEC 75x (LONG)" in fired_frame["event"]["message"]

    assert len(sent_messages) == 1
    assert sent_messages[0].startswith("🚨 FIRED: Analyst lost their job on ZEC 75x (LONG)")
    assert "Paper Equity: $" in sent_messages[0]
