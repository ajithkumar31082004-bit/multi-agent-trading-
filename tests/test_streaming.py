"""Tests for astream_events WebSocket JSON streaming and FastAPI endpoint."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.graph import build_trading_graph
from xauusd_trading.mocks import build_scenarios, make_base_xauusd_state
from xauusd_trading.streaming import create_streaming_app, stream_trading_events


async def test_stream_trading_events_happy_path():
    settings = Settings(paper_trading=True, llm_provider="mock")
    graph = build_trading_graph(settings=settings)
    state = make_base_xauusd_state("stream-happy")

    events = [ev async for ev in stream_trading_events(graph, state, thread_id="stream-happy")]
    event_types = [ev.event_type for ev in events]

    assert event_types[0] == "run_started"
    assert event_types[-1] == "run_completed"
    assert "veto_passed" in event_types
    assert "order_processed" in event_types
    assert events[-1].payload["final_status"] == "EXECUTED"

    # Every event must serialize cleanly to valid JSON for WebSocket transport
    for ev in events:
        parsed = json.loads(ev.to_ws_json())
        assert parsed["symbol"] == "XAU/USD"


async def test_stream_trading_events_veto_abort():
    settings = Settings(paper_trading=True, llm_provider="mock")
    graph = build_trading_graph(settings=settings)
    state = build_scenarios()["veto_news_blackout"]

    events = [ev async for ev in stream_trading_events(graph, state, thread_id="stream-veto")]
    event_types = [ev.event_type for ev in events]

    assert "veto_triggered" in event_types
    assert "trade_aborted" in event_types
    assert "order_processed" not in event_types
    assert events[-1].payload["final_status"] == "NO_TRADE"


def test_fastapi_health_and_websocket():
    settings = Settings(paper_trading=True, llm_provider="mock")
    app = create_streaming_app(settings)
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["symbol"] == "XAU/USD"
    assert resp.json()["paper_trading"] is True

    with client.websocket_connect("/ws/trading") as ws:
        ws.send_text(json.dumps(make_base_xauusd_state("ws-test-1")))
        received = []
        while True:
            msg = json.loads(ws.receive_text())
            received.append(msg)
            if msg["event_type"] in {"run_completed", "stream_error"}:
                break

    assert received[0]["event_type"] == "run_started"
    assert received[-1]["event_type"] == "run_completed"
    assert received[-1]["payload"]["final_status"] == "EXECUTED"
