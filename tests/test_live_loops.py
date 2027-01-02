"""Unit and integration tests for public ZEC/USDT WS feed and XAU/USD candle-close auto-eval loop."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.feeds.base import MarketTick
from xauusd_trading.feeds.candle_aggregator import CandleCloseAggregator, floor_utc_bucket
from xauusd_trading.feeds.zcash_ws_feed import (
    ZcashFeedHealth,
    ZcashPublicWsFeed,
    ZcashTick,
    _is_stale,
    build_provider_spec,
    parse_binance_ticker,
    parse_bybit_ticker,
    parse_okx_ticker,
)
from xauusd_trading.memory import TradeMemoryStore
from xauusd_trading.risk import DailyCircuitBreaker
from xauusd_trading.streaming import TradingBroadcastHub, create_streaming_app


def test_parse_binance_bybit_okx_tickers_and_invalid_payloads():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    b_tick = parse_binance_ticker(json.dumps({"e": "24hrTicker", "E": now_ms, "s": "ZECUSDT", "c": "910.4050"}))
    assert b_tick is not None
    assert b_tick.symbol == "ZEC/USDT"
    assert b_tick.price == 910.405
    assert b_tick.source == "binance_vision"

    by_tick = parse_bybit_ticker(
        json.dumps({"topic": "tickers.ZECUSDT", "ts": now_ms, "data": {"lastPrice": "910.58"}})
    )
    assert by_tick is not None
    assert by_tick.price == 910.58
    assert by_tick.source == "bybit"

    by_list_tick = parse_bybit_ticker(
        json.dumps({"topic": "tickers.ZECUSDT", "ts": now_ms, "data": [{"markPrice": "911.12"}]})
    )
    assert by_list_tick is not None
    assert by_list_tick.price == 911.12

    okx_tick = parse_okx_ticker(
        json.dumps({"arg": {"channel": "tickers", "instId": "ZEC-USDT"}, "data": [{"last": "910.77", "ts": str(now_ms)}]})
    )
    assert okx_tick is not None
    assert okx_tick.price == 910.77
    assert okx_tick.source == "okx"

    # Malformed / non-ticker / zero-price messages must safely return None
    assert parse_binance_ticker("{not-json") is None
    assert parse_binance_ticker(json.dumps({"E": now_ms, "c": "0"})) is None
    assert parse_bybit_ticker(json.dumps({"op": "subscribe", "success": True})) is None
    assert parse_okx_ticker(json.dumps({"event": "subscribe", "arg": {"channel": "tickers"}})) is None
    assert parse_okx_ticker(json.dumps({"data": [{"last": "-1.0", "ts": str(now_ms)}]})) is None


def test_build_provider_spec_uses_non_blocked_endpoints():
    b_url, b_sub = build_provider_spec("binance_vision", "ZEC/USDT")
    assert b_url == "wss://data-stream.binance.vision/ws/zecusdt@ticker"
    assert b_sub is None

    by_url, by_sub = build_provider_spec("bybit", "ZECUSDT")
    assert by_url == "wss://stream.bybit.com/v5/public/linear"
    assert by_sub == {"op": "subscribe", "args": ["tickers.ZECUSDT"]}

    okx_url, okx_sub = build_provider_spec("okx", "ZECUSDT")
    assert okx_url == "wss://ws.okx.com/ws/v5/public"
    assert ":8443" not in okx_url
    assert okx_sub == {"op": "subscribe", "args": [{"channel": "tickers", "instId": "ZEC-USDT"}]}


def test_is_stale_filter():
    now = datetime(2027, 1, 2, 12, 0, 30, tzinfo=timezone.utc)
    assert _is_stale((now - timedelta(seconds=5)).isoformat(), 30.0, now_dt=now) is False
    assert _is_stale((now - timedelta(seconds=31)).isoformat(), 30.0, now_dt=now) is True
    assert _is_stale("not-a-timestamp", 30.0, now_dt=now) is True


async def test_zcash_ws_feed_failover_stale_drop_and_clean_close():
    now_dt = datetime.now(timezone.utc)
    fresh_ms = int(now_dt.timestamp() * 1000)
    stale_ms = int((now_dt - timedelta(seconds=120)).timestamp() * 1000)
    connect_urls: list[str] = []

    class FakeWs:
        def __init__(self, messages: list[str]) -> None:
            self._messages = list(messages)
            self.sent: list[str] = []

        async def __aenter__(self) -> FakeWs:
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def send(self, msg: str) -> None:
            self.sent.append(msg)

        async def recv(self) -> str:
            if not self._messages:
                await asyncio.sleep(0.05)
                raise RuntimeError("eof")
            return self._messages.pop(0)

    def fake_connect(url: str, **_kwargs):
        connect_urls.append(url)
        if "binance.vision" in url:
            raise OSError("simulated disconnect")
        return FakeWs(
            [
                json.dumps({"op": "subscribe", "success": True}),
                json.dumps({"topic": "tickers.ZECUSDT", "ts": stale_ms, "data": {"lastPrice": "900.0"}}),
                json.dumps({"topic": "tickers.ZECUSDT", "ts": fresh_ms, "data": {"lastPrice": "910.25"}}),
            ]
        )

    feed = ZcashPublicWsFeed(
        provider="auto",
        symbol="ZECUSDT",
        min_emit_interval_seconds=0.1,
        stale_tick_seconds=30.0,
        max_backoff_seconds=1.0,
    )

    with patch("websockets.connect", side_effect=fake_connect), patch(
        "xauusd_trading.feeds.zcash_ws_feed.asyncio.sleep", return_value=None
    ):
        gen = feed.stream_ticks()
        tick = await asyncio.wait_for(gen.__anext__(), timeout=3.0)
        await feed.close()
        await gen.aclose()

    assert tick.source == "bybit"
    assert tick.price == 910.25
    assert "binance.vision" in connect_urls[0]
    assert "bybit" in connect_urls[1]
    health = feed.health()
    assert health.reconnect_count == 1
    assert health.stale_ticks_dropped == 1
    assert health.ticks_received == 2
    assert health.ticks_emitted == 1
    assert health.connected is False


def test_candle_aggregator_bucketing_rollover_late_tick_and_duplicate_guard():
    assert floor_utc_bucket("2027-01-02T10:14:59Z", 15).isoformat() == "2027-01-02T10:00:00+00:00"
    assert floor_utc_bucket("2027-01-02T10:15:00Z", 15).isoformat() == "2027-01-02T10:15:00+00:00"

    agg = CandleCloseAggregator(interval_minutes=15, enabled=True)
    t1 = MarketTick(symbol="XAU/USD", bid=2680.0, ask=2680.2, spread=2.0, timestamp="2027-01-02T10:01:00Z", source="OANDA")
    t2 = MarketTick(symbol="XAU/USD", bid=2682.0, ask=2682.2, spread=2.0, timestamp="2027-01-02T10:08:00Z", source="OANDA")
    t3 = MarketTick(symbol="XAU/USD", bid=2679.0, ask=2679.2, spread=2.0, timestamp="2027-01-02T10:14:50Z", source="OANDA")
    t_late = MarketTick(symbol="XAU/USD", bid=2675.0, ask=2675.2, spread=2.0, timestamp="2027-01-02T09:59:00Z", source="OANDA")
    t_roll = MarketTick(symbol="XAU/USD", bid=2681.0, ask=2681.2, spread=2.0, timestamp="2027-01-02T10:15:05Z", source="OANDA")

    assert agg.ingest_tick(t1) is None
    assert agg.ingest_tick(t2) is None
    assert agg.ingest_tick(t3) is None
    assert agg.ingest_tick(t_late) is None  # out-of-order late tick ignored
    closed = agg.ingest_tick(t_roll)
    assert closed is not None
    assert closed.timestamp == "2027-01-02T10:00:00+00:00"
    assert closed.open == 2680.1
    assert closed.high == 2682.1
    assert closed.low == 2679.1
    assert closed.close == 2679.1
    assert closed.volume == 3.0

    # Duplicate-close guard & in-flight guard
    assert agg.should_evaluate(closed) is True
    assert agg.should_evaluate(closed) is False
    assert agg.duplicates_skipped == 1

    agg.in_flight = True
    next_bar = closed.model_copy(update={"timestamp": "2027-01-02T10:15:00+00:00"})
    assert agg.should_evaluate(next_bar) is False
    agg.mark_eval_finished(status="EXECUTED")
    assert agg.evaluations_completed == 1
    assert agg.last_eval_status == "EXECUTED"
    assert agg.should_evaluate(next_bar) is True

    agg.mark_eval_finished(status="CIRCUIT_BREAKER_BLOCKED", error="daily loss limit")
    assert agg.evaluations_completed == 1
    assert agg.last_eval_status == "CIRCUIT_BREAKER_BLOCKED"
    assert agg.last_eval_error == "daily loss limit"

    state = agg.build_trading_state(closed_bar=closed, run_id="auto-test-1", equity_usd=100_000.0)
    assert set(state["timeframe_data"].keys()) == {"M15", "H1", "H4", "D1"}
    assert len(state["candle_history"]["M15"]) == 1
    assert state["symbol"] == "XAU/USD"


async def test_hub_auto_eval_runs_once_per_closed_candle_and_respects_circuit_breaker():
    cfg = Settings(
        paper_trading=True,
        llm_provider="mock",
        zcash_live_feed_enabled=False,
        auto_eval_enabled=True,
        auto_eval_timeframe_minutes=15,
        trade_memory_db_path=":memory:",
    )
    hub = TradingBroadcastHub(cfg, trade_memory=TradeMemoryStore(":memory:"))

    # Emit ticks crossing the 10:15 UTC boundary
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    bucket_minute = (now.minute // 15) * 15
    cur_bucket_start = now.replace(minute=bucket_minute)
    prev_bucket_start = cur_bucket_start - timedelta(minutes=15)

    await hub.publish_tick(
        MarketTick(
            symbol="XAU/USD",
            bid=2680.0,
            ask=2680.2,
            spread=2.0,
            timestamp=(prev_bucket_start + timedelta(minutes=1)).isoformat(),
            source="OANDA",
        )
    )
    await hub.publish_tick(
        MarketTick(
            symbol="XAU/USD",
            bid=2681.0,
            ask=2681.2,
            spread=2.0,
            timestamp=(cur_bucket_start + timedelta(seconds=10)).isoformat(),
            source="OANDA",
        )
    )
    assert len(hub._eval_tasks) == 1
    await asyncio.gather(*list(hub._eval_tasks))

    status = hub.candle_aggregator.status()
    assert status["evaluations_completed"] == 1
    assert status["last_eval_status"] in {"EXECUTED", "NO_TRADE"}

    # Re-evaluating the exact same closed bar must be blocked by duplicate guard
    same_bar = list(hub.candle_aggregator.closed_bars)[-1]
    assert hub.candle_aggregator.should_evaluate(same_bar) is False
    assert hub.candle_aggregator.duplicates_skipped == 1

    # Circuit breaker tripped must skip next candle-close auto-eval cleanly
    breaker = DailyCircuitBreaker(
        max_daily_loss_pct=3.0,
        max_consecutive_losses=1,
        reference_equity_usd=100_000.0,
    )
    breaker.record_trade_result(-500.0)
    hub_cb = TradingBroadcastHub(
        cfg,
        trade_memory=TradeMemoryStore(":memory:"),
        circuit_breaker=breaker,
    )
    await hub_cb.publish_tick(
        MarketTick(
            symbol="XAU/USD",
            bid=2680.0,
            ask=2680.2,
            spread=2.0,
            timestamp=(prev_bucket_start + timedelta(minutes=2)).isoformat(),
            source="OANDA",
        )
    )
    await hub_cb.publish_tick(
        MarketTick(
            symbol="XAU/USD",
            bid=2682.0,
            ask=2682.2,
            spread=2.0,
            timestamp=(cur_bucket_start + timedelta(seconds=15)).isoformat(),
            source="OANDA",
        )
    )
    assert len(hub_cb._eval_tasks) == 0
    assert hub_cb.candle_aggregator.last_eval_status == "CIRCUIT_BREAKER_BLOCKED"
    assert hub_cb.candle_aggregator.evaluations_completed == 0


def test_lifespan_pumps_zcash_feed_and_exposes_health_and_ws_updates():
    class StubZcashFeed:
        enabled = True

        def __init__(self) -> None:
            self._health = ZcashFeedHealth(enabled=True, provider="BINANCE_VISION", connected=False)
            self._closed = False

        def health(self) -> ZcashFeedHealth:
            return self._health.model_copy()

        async def close(self) -> None:
            self._closed = True
            self._health = self._health.model_copy(update={"connected": False})

        async def stream_ticks(self):
            self._health = self._health.model_copy(update={"connected": True})
            for p in (910.0, 911.5):
                if self._closed:
                    return
                ts = datetime.now(timezone.utc).isoformat()
                self._health = self._health.model_copy(
                    update={
                        "ticks_received": self._health.ticks_received + 1,
                        "ticks_emitted": self._health.ticks_emitted + 1,
                        "last_price": p,
                        "last_tick_utc": ts,
                    }
                )
                yield ZcashTick(price=p, timestamp=ts, source="binance_vision")
                await asyncio.sleep(0.01)

    cfg = Settings(
        paper_trading=True,
        llm_provider="mock",
        zcash_live_feed_enabled=True,
        trade_memory_db_path=":memory:",
    )
    stub = StubZcashFeed()
    app = create_streaming_app(
        cfg,
        zcash_feed=stub,  # type: ignore[arg-type]
        trade_memory=TradeMemoryStore(":memory:"),
    )

    with TestClient(app) as client:
        with client.websocket_connect("/ws/trading") as ws:
            ws.send_text(json.dumps({"type": "subscribe"}))
            snap = json.loads(ws.receive_text())
            assert "zcashFeedHealth" in snap
            assert "autoEval" in snap

        import time

        health = client.get("/health").json()
        for _ in range(100):
            if health["zcash_feed_health"]["ticks_emitted"] >= 2 and client.get("/zcash-desk/status").json()["lastPrice"] == pytest.approx(911.5):
                break
            time.sleep(0.01)
            health = client.get("/health").json()

        assert health["zcash_feed_health"]["provider"] == "BINANCE_VISION"
        assert health["zcash_feed_health"]["ticks_emitted"] == 2
        assert health["zcash_feed_health"]["last_price"] == 911.5
        assert health["auto_eval"]["enabled"] is True

        z_status = client.get("/zcash-desk/status").json()
        assert z_status["paperOnly"] is True
        assert z_status["lastPrice"] == pytest.approx(911.5)
        assert z_status["pivotPrice"] == pytest.approx(910.0)
        assert z_status["activeLegCount"] == 1  # +0.1648% > 0.155% triggered Analyst LONG
        assert z_status["feedHealth"]["ticks_emitted"] == 2
