"""Tests for OANDA/MT5 market feeds, async Supabase writer, CORS, and dashboard WS protocol."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.feeds.mt5 import MT5MarketFeedAdapter
from xauusd_trading.feeds.oanda import OandaMarketFeedAdapter
from xauusd_trading.persistence.supabase_writer import SupabaseAsyncWriter
from xauusd_trading.streaming import create_streaming_app


def test_oanda_parse_stream_line_handles_valid_heartbeat_and_stale():
    cfg = Settings(
        feed_provider="oanda",
        oanda_api_token="tok",
        oanda_account_id="101-001-123456-001",
        oanda_environment="practice",
    )
    adapter = OandaMarketFeedAdapter(cfg, max_tick_age_seconds=5.0)
    now = datetime(2026, 12, 27, 15, 0, 10, tzinfo=timezone.utc)

    # Heartbeat ignored
    assert adapter.parse_stream_line(json.dumps({"type": "HEARTBEAT", "time": now.isoformat()}), now_utc=now) is None

    # Valid tick normalized
    fresh_ts = (now - timedelta(seconds=1)).isoformat()
    line = json.dumps(
        {
            "type": "PRICE",
            "instrument": "XAU_USD",
            "time": fresh_ts,
            "bids": [{"price": "2684.30"}],
            "asks": [{"price": "2684.52"}],
        }
    )
    tick = adapter.parse_stream_line(line, now_utc=now)
    assert tick is not None
    assert tick.symbol == "XAU/USD"
    assert tick.bid == 2684.30
    assert tick.ask == 2684.52
    assert tick.spread == 2.2
    assert tick.source == "OANDA"

    # Stale tick (>5s old) dropped and counted
    stale_ts = (now - timedelta(seconds=9)).isoformat()
    stale_line = json.dumps(
        {
            "type": "PRICE",
            "instrument": "XAU_USD",
            "time": stale_ts,
            "bids": [{"price": "2684.10"}],
            "asks": [{"price": "2684.30"}],
        }
    )
    assert adapter.parse_stream_line(stale_line, now_utc=now) is None
    assert adapter.health().stale_ticks_dropped == 1


def test_mt5_normalize_tick():
    cfg = Settings(feed_provider="mt5", mt5_poll_interval_ms=250)
    adapter = MT5MarketFeedAdapter(cfg)
    raw = SimpleNamespace(bid=2685.10, ask=2685.35, time=1798383600)
    tick = adapter.normalize_tick(raw)
    assert tick is not None
    assert tick.symbol == "XAU/USD"
    assert tick.bid == 2685.10
    assert tick.ask == 2685.35
    assert tick.spread == 2.5
    assert tick.source == "MT5"


async def test_supabase_writer_batches_and_upserts():
    cfg = Settings(
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="service-role-secret",
    )
    writer = SupabaseAsyncWriter(cfg)
    writer.enqueue_audit_event(
        {
            "timestamp": "2026-12-27T15:00:00Z",
            "source": "veto_gate_node",
            "severity": "VETO",
            "eventType": "VETO_TRIGGERED",
            "summary": "spread spike",
            "payload": {"spread": 6.4},
        }
    )
    writer.enqueue_agent_snapshot(
        {
            "id": "market_scanner",
            "name": "Market Scanner",
            "role": "Market Data",
            "status": "VETOED",
            "confidence": 0.99,
            "lastMessage": "spread spike",
            "latencyMs": 14,
            "updatedAt": "2026-12-27T15:00:00Z",
        }
    )
    writer.enqueue_veto_state(
        {
            "active": True,
            "status": "VETOED",
            "ruleId": "SPREAD_LIQUIDITY_VETO",
            "reason": "6.4p > 3.5p",
            "triggeredBy": "market_scanner_node",
            "threshold": "3.5p",
            "observedValue": "6.4p",
            "updatedAt": "2026-12-27T15:00:00Z",
        }
    )
    writer.enqueue_execution_order(
        {
            "idempotencyKey": "xau-abc123",
            "symbol": "XAU/USD",
            "action": "BUY",
            "orderType": "MARKET",
            "entry": 2684.43,
            "stopLoss": 2676.42,
            "takeProfit": 2706.24,
            "atrBufferUsd": 2.1,
            "lotSize": 1.25,
            "rrRatio": 2.72,
            "riskPct": 0.99,
            "mode": "dry-run",
            "brokerProvider": "paper",
            "brokerOrderId": "PAPER-1001",
            "brokerStatus": "FILLED",
            "slippagePips": 0.3,
            "summary": "FILLED BUY 1.25 lots",
        }
    )

    mock_resp = MagicMock(status_code=201, text="")
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.aclose = AsyncMock()

    with patch("xauusd_trading.persistence.supabase_writer.httpx.AsyncClient", return_value=mock_client):
        await writer.flush_once()

    assert mock_client.post.await_count == 4
    called_urls = [c.args[0] for c in mock_client.post.await_args_list]
    assert called_urls[0].endswith("/rest/v1/audit_logs")
    assert called_urls[1].endswith("/rest/v1/agent_snapshots?on_conflict=id")
    assert called_urls[2].endswith("/rest/v1/veto_gate_state?on_conflict=id")
    assert called_urls[3].endswith("/rest/v1/execution_orders?on_conflict=idempotency_key")

    order_call = mock_client.post.await_args_list[3]
    assert order_call.kwargs["headers"]["Prefer"] == "resolution=ignore-duplicates,return=minimal"
    order_row = order_call.kwargs["json"][0]
    assert order_row["idempotency_key"] == "xau-abc123"
    assert order_row["entry_price"] == 2684.43
    assert order_row["atr_buffer_usd"] == 2.1
    assert order_row["lot_size"] == 1.25
    assert order_row["broker_status"] == "FILLED"


def test_supabase_writer_opaque_secret_key_header_format():
    opaque_cfg = Settings(
        supabase_url="https://example.supabase.co",
        supabase_secret_key="sb_secret_dummyOpaqueKeyValue",
    )
    opaque_writer = SupabaseAsyncWriter(opaque_cfg)
    h_opaque = opaque_writer._headers()
    assert h_opaque["apikey"] == "sb_secret_dummyOpaqueKeyValue"
    assert "Authorization" not in h_opaque

    legacy_cfg = Settings(
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.legacy",
    )
    legacy_writer = SupabaseAsyncWriter(legacy_cfg)
    h_legacy = legacy_writer._headers()
    assert h_legacy["apikey"] == legacy_cfg.supabase_service_role_key
    assert h_legacy["Authorization"] == f"Bearer {legacy_cfg.supabase_service_role_key}"


def test_dashboard_ws_subscribe_ping_and_scenario_flow():
    cfg = Settings(
        paper_trading=True,
        llm_provider="mock",
        cors_allowed_origins="http://localhost:5173,https://gold-desk.vercel.app",
    )
    app = create_streaming_app(cfg)
    client = TestClient(app)

    # CORS preflight / health check
    r = client.get("/health", headers={"Origin": "https://gold-desk.vercel.app"})
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "https://gold-desk.vercel.app"

    # Dashboard subscribe + ping + run_scenario
    with client.websocket_connect("/ws/trading", headers={"Origin": "http://localhost:5173"}) as ws:
        ws.send_text(json.dumps({"type": "subscribe"}))
        snap = json.loads(ws.receive_text())
        assert snap["type"] == "snapshot"
        assert len(snap["agents"]) == 6
        assert [a["name"] for a in snap["agents"]] == [
            "Market Scanner",
            "Liquidity Agent",
            "Technical Agent",
            "Sentiment Agent",
            "Risk Management",
            "Execution Agent",
        ]
        assert snap["vetoGate"]["status"] == "OPEN"
        assert "executionOrders" in snap

        ws.send_text(json.dumps({"type": "ping", "ts": 123.4}))
        pong = json.loads(ws.receive_text())
        assert pong["type"] == "pong"
        assert pong["clientTs"] == 123.4

        ws.send_text(json.dumps({"type": "run_scenario", "scenario": "happy_path_bullish"}))
        seen_order = False
        for _ in range(40):
            frame = json.loads(ws.receive_text())
            if frame.get("type") == "order_update" and frame["order"]["brokerStatus"] == "FILLED":
                seen_order = True
                assert frame["order"]["entry"] is not None
                assert frame["order"]["atrBufferUsd"] is not None
                assert frame["order"]["idempotencyKey"].startswith("xau-")
                break
        assert seen_order is True

        ws.send_text(json.dumps({"type": "run_scenario", "scenario": "veto_news_blackout"}))
        seen_veto = False
        seen_risk_reset = False
        seen_exec_vetoed = False
        for _ in range(50):
            frame = json.loads(ws.receive_text())
            if frame.get("type") == "veto_update" and frame["vetoGate"]["status"] == "VETOED":
                seen_veto = True
                assert frame["vetoGate"]["ruleId"] == "NEWS_BLACKOUT_VETO"
                assert "NEWS_BLACKOUT_VETO" in frame["vetoGate"]["triggeredRules"]
                assert frame["vetoGate"]["threshold"] == "outside +/-30m window"
                assert len(frame["vetoGate"]["reasons"]) >= 1
            elif frame.get("type") == "agent_update":
                if frame["agent"]["id"] == "risk" and frame["agent"]["status"] == "IDLE":
                    seen_risk_reset = True
                elif frame["agent"]["id"] == "execution" and frame["agent"]["status"] == "VETOED":
                    seen_exec_vetoed = True
            if seen_veto and seen_risk_reset and seen_exec_vetoed:
                break
        assert seen_veto is True
        assert seen_risk_reset is True
        assert seen_exec_vetoed is True


def test_dashboard_ws_rejects_disallowed_origin():
    cfg = Settings(cors_allowed_origins="http://localhost:5173")
    app = create_streaming_app(cfg)
    client = TestClient(app)
    try:
        with client.websocket_connect("/ws/trading", headers={"Origin": "https://evil.example.com"}) as ws:
            ws.receive_text()
        assert False, "Expected disallowed origin WebSocket to close with 1008"
    except Exception:
        pass
