"""Real-time dashboard state streaming using LangGraph `astream_events` -> WebSocket JSON.

Integrates:
- CORS & WebSocket origin allowlists for localhost:5173 and production Vercel domain
- Live XAU/USD MarketFeedAdapter (OANDA v20 Practice / MT5 Demo) with health reporting
- Non-blocking async batched Supabase persistence queue for audit logs & snapshots
- Dual WebSocket protocol:
  1. Dashboard subscription mode (`{"type": "subscribe"}` / `{"type": "ping"}` / `{"type": "run_scenario"}`)
     emitting `snapshot`, `agent_update`, `veto_update`, `audit_event`, `market_tick`, `pong`.
  2. Direct graph run mode (raw `TradingState` JSON payload) emitting `run_started` .. `run_completed`.
"""

from __future__ import annotations

import asyncio
import json
import math
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.feeds import (
    FeedHealth,
    MacroNewsEnricher,
    MarketFeedAdapter,
    MarketTick,
    get_market_feed_adapter,
)
from xauusd_trading.graph import build_trading_graph, get_run_config, managed_checkpointer
from xauusd_trading.mocks import build_scenarios
from xauusd_trading.persistence import SupabaseAsyncWriter
from xauusd_trading.schemas import TradingState
from xauusd_trading.strategies import (
    InstitutionalStrategyRegistry,
    OHLCVBar,
    StrategySuiteSnapshot,
)

DASHBOARD_NODES = {
    "market_scanner_node",
    "liquidity_node",
    "technical_node",
    "sentiment_node",
    "veto_gate_node",
    "risk_node",
    "secondary_risk_veto_node",
    "execution_node",
    "veto_abort_node",
}

NODE_TO_AGENT_META: dict[str, dict[str, str]] = {
    "market_scanner_node": {"id": "market_scanner", "name": "Market Scanner", "role": "Market Data"},
    "liquidity_node": {"id": "liquidity", "name": "Liquidity Agent", "role": "Signal Engine"},
    "technical_node": {"id": "technical", "name": "Technical Agent", "role": "Compliance"},
    "sentiment_node": {"id": "sentiment", "name": "Sentiment Agent", "role": "Macro/News"},
    "risk_node": {"id": "risk", "name": "Risk Management", "role": "Risk Manager"},
    "execution_node": {"id": "execution", "name": "Execution Agent", "role": "Execution"},
}


class DashboardStreamEvent(BaseModel):
    """Canonical WebSocket JSON envelope emitted for direct LangGraph runs."""

    model_config = ConfigDict(extra="forbid")

    event_type: str
    run_id: str
    symbol: str = "XAU/USD"
    node: str | None = None
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_ws_json(self) -> str:
        return self.model_dump_json()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _synthesize_m15_bars(
    anchor_price: float = 2684.4,
    count: int = 96,
    *,
    drift: float = 0.08,
    end_dt: datetime | None = None,
) -> list[OHLCVBar]:
    """Build deterministic M15 bars anchored at `anchor_price` for telemetry before live candles arrive."""
    ref_end = end_dt or datetime(2027, 1, 2, 13, 30, 0, tzinfo=timezone.utc)
    start = ref_end - timedelta(minutes=15 * (count - 1))
    bars: list[OHLCVBar] = []
    p = anchor_price - drift * count * 0.5
    for i in range(count):
        ts = (start + timedelta(minutes=15 * i)).isoformat()
        wave = math.sin(i * 0.28) * 1.15
        delta = drift + wave * 0.35 + (0.65 if i % 6 == 2 else -0.45 if i % 7 == 0 else 0.12)
        o = round(p, 2)
        c = round(o + delta, 2)
        wick_up = 1.15 + (0.9 if i % 11 == 0 else 0.35)
        wick_dn = 1.05 + (0.95 if i % 9 == 0 else 0.30)
        h = round(max(o, c) + wick_up, 2)
        l = round(min(o, c) - wick_dn, 2)
        vol = round(1150.0 + (i % 8) * 180.0 + (620.0 if i == count - 1 else 0.0), 1)
        bars.append(OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=vol))
        p = c
    # Re-anchor final close cleanly at requested spot price
    shift = anchor_price - bars[-1].close
    return [
        OHLCVBar(
            timestamp=b.timestamp,
            open=round(b.open + shift, 2),
            high=round(b.high + shift, 2),
            low=round(b.low + shift, 2),
            close=round(b.close + shift, 2),
            volume=b.volume,
        )
        for b in bars
    ]


def _extract_safe_snapshot(output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        return {}
    allowed_keys = {
        "market_context",
        "liquidity_report",
        "technical_report",
        "sentiment_report",
        "veto_gate_result",
        "risk_plan",
        "execution_order",
        "strategy_suite",
        "final_status",
        "audit_log",
    }
    return {k: output[k] for k in allowed_keys if k in output and output[k] is not None}


async def stream_trading_events(
    graph: Any,
    initial_state: TradingState,
    *,
    thread_id: str,
) -> AsyncIterator[DashboardStreamEvent]:
    """Stream LangGraph `astream_events(version='v2')` as typed dashboard WebSocket events."""
    run_id = initial_state.get("run_id", thread_id)
    symbol = initial_state.get("symbol", "XAU/USD")
    config = get_run_config(thread_id)

    yield DashboardStreamEvent(
        event_type="run_started",
        run_id=run_id,
        symbol=symbol,
        payload={"thread_id": thread_id, "timestamp_utc": initial_state.get("timestamp_utc")},
    )

    final_state: dict[str, Any] = {}

    async for event in graph.astream_events(initial_state, config=config, version="v2"):
        kind = event.get("event", "")
        name = event.get("name", "")
        data = event.get("data", {})

        if name not in DASHBOARD_NODES:
            continue

        if kind == "on_chain_start":
            yield DashboardStreamEvent(
                event_type="node_started",
                run_id=run_id,
                symbol=symbol,
                node=name,
                payload={"status": "running"},
            )
        elif kind == "on_chain_end":
            output = data.get("output")
            delta = _extract_safe_snapshot(output)
            if delta:
                final_state.update({k: v for k, v in delta.items() if k != "audit_log"})
                if "audit_log" in delta:
                    final_state.setdefault("audit_log", []).extend(delta["audit_log"])

            event_type = "node_completed"
            if name in {"veto_gate_node", "secondary_risk_veto_node"}:
                veto = delta.get("veto_gate_result", {})
                event_type = "veto_passed" if veto.get("passed") else "veto_triggered"
            elif name == "veto_abort_node":
                event_type = "trade_aborted"
            elif name == "execution_node":
                event_type = "order_processed"

            yield DashboardStreamEvent(
                event_type=event_type,
                run_id=run_id,
                symbol=symbol,
                node=name,
                payload=delta,
            )

    yield DashboardStreamEvent(
        event_type="run_completed",
        run_id=run_id,
        symbol=symbol,
        payload={
            "final_status": final_state.get("final_status", "UNKNOWN"),
            "veto_gate_result": final_state.get("veto_gate_result"),
            "risk_plan": final_state.get("risk_plan"),
            "execution_order": final_state.get("execution_order"),
            "audit_count": len(final_state.get("audit_log", [])),
        },
    )


class TradingBroadcastHub:
    """In-memory dashboard state hub fanning out incremental events to WS clients + Supabase queue."""

    def __init__(self, settings: Settings, supabase_writer: SupabaseAsyncWriter | None = None) -> None:
        self.settings = settings
        self.supabase = supabase_writer
        self._clients: set[WebSocket] = set()
        self._seq = 0
        self._audit_buffer: list[dict[str, Any]] = []
        self._max_audit_buffer = 1000
        self._execution_orders: list[dict[str, Any]] = []
        self._max_orders_buffer = 200
        self.latest_risk_plan: dict[str, Any] | None = None
        self.latest_tick: MarketTick | None = None
        self.feed_health = FeedHealth(provider="NONE", connected=False)
        self.suite_registry = InstitutionalStrategyRegistry(
            overrides_json=settings.strategy_overrides_json,
            moon_phases_weight=settings.moon_phases_weight,
        )
        self._m15_bars: list[OHLCVBar] = _synthesize_m15_bars()
        self._tick_recalc_counter = 0
        self.strategy_suite: dict[str, Any] = self.suite_registry.evaluate(
            self._m15_bars, timeframe="M15"
        ).to_compact_ws_payload()
        self.agents: dict[str, dict[str, Any]] = {
            meta["id"]: {
                "id": meta["id"],
                "name": meta["name"],
                "role": meta["role"],
                "status": "IDLE",
                "confidence": None,
                "lastMessage": "Awaiting next evaluation cycle.",
                "latencyMs": 0,
                "updatedAt": _utc_now(),
            }
            for meta in NODE_TO_AGENT_META.values()
        }
        self.veto_gate: dict[str, Any] = {
            "active": True,
            "status": "OPEN",
            "triggeredRules": [],
            "reasons": [],
            "updatedAt": _utc_now(),
        }

    def snapshot_message(self) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "timestamp": _utc_now(),
            "agents": list(self.agents.values()),
            "vetoGate": self.veto_gate,
            "auditEvents": self._audit_buffer[-200:],
            "executionOrders": self._execution_orders[-100:],
            "riskPlan": self.latest_risk_plan,
            "marketTick": self.latest_tick.model_dump(mode="json") if self.latest_tick else None,
            "feedHealth": self.feed_health.model_dump(mode="json"),
            "strategySuite": self.strategy_suite,
            "strategySignals": self.strategy_suite.get("signals", []),
        }

    async def register(self, ws: WebSocket) -> None:
        self._clients.add(ws)
        await ws.send_text(json.dumps(self.snapshot_message()))

    def unregister(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        if not self._clients:
            return
        raw = json.dumps(message)
        stale: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(raw)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._clients.discard(ws)

    async def publish_strategy_update(self, suite: dict[str, Any]) -> None:
        self.strategy_suite = suite
        await self.broadcast(
            {
                "type": "strategy_update",
                "strategySuite": suite,
                "strategySignals": suite.get("signals", []),
            }
        )

    async def publish_tick(self, tick: MarketTick) -> None:
        self.latest_tick = tick
        mid = round((tick.bid + tick.ask) / 2.0, 2)
        if self._m15_bars:
            last = self._m15_bars[-1]
            self._m15_bars[-1] = OHLCVBar(
                timestamp=tick.timestamp,
                open=last.open,
                high=max(last.high, mid),
                low=min(last.low, mid),
                close=mid,
                volume=round(last.volume + 12.0, 1),
            )
            self._tick_recalc_counter += 1
            if self._tick_recalc_counter % 5 == 0:
                refreshed = self.suite_registry.evaluate(
                    self._m15_bars, timeframe="M15", timestamp_utc=tick.timestamp
                ).to_compact_ws_payload()
                await self.publish_strategy_update(refreshed)
        await self.broadcast({"type": "market_tick", "tick": tick.model_dump(mode="json")})

    async def publish_agent_update(self, agent: dict[str, Any]) -> None:
        self.agents[agent["id"]] = agent
        if self.supabase is not None:
            self.supabase.enqueue_agent_snapshot(agent)
        await self.broadcast({"type": "agent_update", "agent": agent})

    async def publish_veto_update(self, veto: dict[str, Any]) -> None:
        self.veto_gate = veto
        if self.supabase is not None:
            self.supabase.enqueue_veto_state(veto)
        await self.broadcast({"type": "veto_update", "vetoGate": veto})

    async def publish_order_update(self, order: dict[str, Any]) -> None:
        self._execution_orders.append(order)
        if len(self._execution_orders) > self._max_orders_buffer:
            self._execution_orders = self._execution_orders[-self._max_orders_buffer :]
        if self.supabase is not None:
            self.supabase.enqueue_execution_order(order)
        await self.broadcast(
            {
                "type": "order_update",
                "order": order,
                "riskPlan": self.latest_risk_plan,
            }
        )

    async def publish_audit_event(
        self,
        *,
        source: str,
        severity: str,
        event_type: str,
        summary: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self._seq += 1
        event = {
            "id": str(uuid.uuid4()),
            "seq": self._seq,
            "timestamp": _utc_now(),
            "source": source,
            "severity": severity,
            "eventType": event_type,
            "summary": summary,
            "payload": payload or {},
        }
        self._audit_buffer.append(event)
        if len(self._audit_buffer) > self._max_audit_buffer:
            self._audit_buffer = self._audit_buffer[-self._max_audit_buffer :]
        if self.supabase is not None:
            self.supabase.enqueue_audit_event(event)
        await self.broadcast({"type": "audit_event", "event": event})

    async def ingest_langgraph_event(self, ev: DashboardStreamEvent) -> None:
        """Translate a LangGraph stream event into incremental dashboard WS frames."""
        node = ev.node or ""
        meta = NODE_TO_AGENT_META.get(node)
        now_ts = ev.timestamp_utc

        if ev.event_type == "node_started" and meta is not None:
            updated = {
                **self.agents[meta["id"]],
                "status": "ANALYZING",
                "lastMessage": f"Running {node}...",
                "updatedAt": now_ts,
            }
            await self.publish_agent_update(updated)
            return

        if ev.event_type in {"node_completed", "order_processed"} and meta is not None:
            p = ev.payload
            status = "APPROVED"
            confidence: float | None = None
            summary = f"{node} completed."

            if node == "market_scanner_node" and "market_context" in p:
                mc = p["market_context"]
                status = "VETOED" if mc.get("news_blackout_active") or mc.get("spread_status") == "spike" else "APPROVED"
                summary = mc.get("summary", summary)
                if "strategy_suite" in p and isinstance(p["strategy_suite"], dict):
                    await self.publish_strategy_update(p["strategy_suite"])
            elif node == "liquidity_node" and "liquidity_report" in p:
                lr = p["liquidity_report"]
                if lr.get("active_unconfirmed_stop_hunt"):
                    status = "VETOED"
                else:
                    bias = lr.get("liquidity_bias", "neutral")
                    status = "SIGNAL_LONG" if bias == "bullish" else ("SIGNAL_SHORT" if bias == "bearish" else "APPROVED")
                confidence = round(1.0 - float(lr.get("stop_hunt_probability", 0.3)), 2)
                summary = lr.get("summary", summary)
            elif node == "technical_node" and "technical_report" in p:
                tr = p["technical_report"]
                action = (tr.get("proposed_setup") or {}).get("action", "HOLD")
                status = "SIGNAL_LONG" if action == "BUY" else ("SIGNAL_SHORT" if action == "SELL" else "IDLE")
                confidence = tr.get("confidence")
                summary = tr.get("summary", summary)
            elif node == "sentiment_node" and "sentiment_report" in p:
                sr = p["sentiment_report"]
                bias = sr.get("directional_bias", "neutral")
                status = "SIGNAL_LONG" if bias == "bullish" else ("SIGNAL_SHORT" if bias == "bearish" else "IDLE")
                confidence = sr.get("confidence")
                summary = sr.get("summary", summary)
            elif node == "risk_node" and "risk_plan" in p:
                rp = p["risk_plan"]
                self.latest_risk_plan = rp
                status = "APPROVED" if rp.get("approved") else "VETOED"
                summary = rp.get("summary", summary)
            elif node == "execution_node" and "execution_order" in p:
                eo = p["execution_order"]
                rp = self.latest_risk_plan or {}
                enriched_order = {
                    "id": eo.get("idempotency_key") or str(uuid.uuid4()),
                    "action": eo.get("action", "HOLD"),
                    "orderType": eo.get("order_type", "NONE"),
                    "symbol": eo.get("symbol", "XAU/USD"),
                    "entry": eo.get("entry"),
                    "stopLoss": eo.get("stop_loss"),
                    "takeProfit": eo.get("take_profit"),
                    "atrBufferUsd": rp.get("atr_buffer_usd"),
                    "lotSize": float(eo.get("lot_size", 0.0)),
                    "rrRatio": rp.get("rr_ratio"),
                    "riskPct": rp.get("risk_pct"),
                    "idempotencyKey": eo.get("idempotency_key", ""),
                    "mode": eo.get("mode", "dry-run"),
                    "brokerProvider": eo.get("broker_provider", "paper"),
                    "brokerOrderId": eo.get("broker_order_id"),
                    "brokerStatus": eo.get("broker_status", "NO_TRADE"),
                    "slippagePips": float(eo.get("slippage_pips", 0.0)),
                    "executedAtUtc": eo.get("executed_at_utc", now_ts),
                    "summary": eo.get("summary", summary),
                }
                await self.publish_order_update(enriched_order)
                status = "APPROVED" if eo.get("broker_status") in {"FILLED", "ACCEPTED"} else "VETOED"
                summary = eo.get("summary", summary)

            await self.publish_agent_update(
                {
                    **self.agents[meta["id"]],
                    "status": status,
                    "confidence": confidence,
                    "lastMessage": summary,
                    "latencyMs": 42,
                    "updatedAt": now_ts,
                }
            )
            audit_payload = {k: v for k, v in p.items() if k != "strategy_suite"}
            if "strategy_suite" in p and isinstance(p["strategy_suite"], dict):
                try:
                    audit_payload["strategy_suite_summary"] = StrategySuiteSnapshot.model_validate(
                        p["strategy_suite"]
                    ).to_audit_summary()
                except Exception:
                    audit_payload["strategy_suite_summary"] = {
                        "active_regime": p["strategy_suite"].get("active_regime"),
                        "dominant_direction": p["strategy_suite"].get("dominant_direction"),
                        "weighted_confidence": p["strategy_suite"].get("weighted_confidence"),
                    }
            await self.publish_audit_event(
                source=node,
                severity="VETO" if status == "VETOED" else "INFO",
                event_type=ev.event_type.upper(),
                summary=summary,
                payload=audit_payload,
            )
            return

        if ev.event_type in {"veto_passed", "veto_triggered"}:
            vg = ev.payload.get("veto_gate_result") or {}
            passed = bool(vg.get("passed"))
            if passed:
                await self.publish_veto_update(
                    {
                        "active": True,
                        "status": "OPEN",
                        "ruleId": None,
                        "triggeredRules": [],
                        "reasons": [],
                        "reason": None,
                        "triggeredBy": None,
                        "threshold": None,
                        "observedValue": None,
                        "updatedAt": now_ts,
                    }
                )
                await self.publish_audit_event(
                    source=node,
                    severity="INFO",
                    event_type="VETO_PASSED",
                    summary=f"{node}: PASSED (risk_score={vg.get('risk_score', 0):.2f})",
                    payload=vg,
                )
            else:
                triggers = vg.get("triggered_by") or ["VETO"]
                reasons = vg.get("reasons") or ["Deterministic veto gate blocked execution."]
                primary_rule = triggers[0]
                rule_thresholds = {
                    "NEWS_BLACKOUT_VETO": f"outside +/-{self.settings.news_blackout_minutes}m window",
                    "SPREAD_LIQUIDITY_VETO": f"spread <= {self.settings.max_spread_pips:.2f} pips",
                    "STALE_DATA_VETO": f"age <= {self.settings.stale_data_seconds}s",
                    "CONFLUENCE_CONFLICT_VETO": f"conflict <= {self.settings.confluence_conflict_confidence:.2f}",
                    "RISK_LIMIT_VETO": (
                        f"DD < {self.settings.max_daily_drawdown_pct:.1f}% · "
                        f"R:R >= {self.settings.min_risk_reward_ratio:.1f}"
                    ),
                }
                threshold_label = rule_thresholds.get(primary_rule, "Policy limit")
                await self.publish_veto_update(
                    {
                        "active": True,
                        "status": "VETOED",
                        "ruleId": primary_rule,
                        "triggeredRules": triggers,
                        "reasons": reasons,
                        "reason": "; ".join(reasons),
                        "triggeredBy": node,
                        "threshold": threshold_label,
                        "observedValue": f"risk_score={vg.get('risk_score', 1.0):.2f}",
                        "updatedAt": now_ts,
                    }
                )
                await self.publish_audit_event(
                    source=node,
                    severity="VETO",
                    event_type="VETO_TRIGGERED",
                    summary=f"[{', '.join(triggers)}] {'; '.join(reasons)}",
                    payload=vg,
                )
            return

        if ev.event_type == "trade_aborted":
            eo = ev.payload.get("execution_order") or {}
            abort_summary = eo.get("summary", "Trade aborted by Veto Gate.")
            veto_stage = ((eo.get("broker_response") or {}).get("veto_stage")) or "pre_risk"
            if veto_stage == "pre_risk":
                self.latest_risk_plan = None
                await self.publish_agent_update(
                    {
                        **self.agents["risk"],
                        "status": "IDLE",
                        "confidence": None,
                        "lastMessage": "Skipped — halted at pre-risk Veto Gate.",
                        "latencyMs": 0,
                        "updatedAt": now_ts,
                    }
                )
            await self.publish_agent_update(
                {
                    **self.agents["execution"],
                    "status": "VETOED",
                    "confidence": None,
                    "lastMessage": abort_summary,
                    "latencyMs": 0,
                    "updatedAt": now_ts,
                }
            )
            await self.publish_order_update(
                {
                    "id": eo.get("idempotency_key") or str(uuid.uuid4()),
                    "action": "HOLD",
                    "orderType": "NONE",
                    "symbol": eo.get("symbol", "XAU/USD"),
                    "entry": None,
                    "stopLoss": None,
                    "takeProfit": None,
                    "atrBufferUsd": None,
                    "lotSize": 0.0,
                    "rrRatio": None,
                    "riskPct": None,
                    "idempotencyKey": eo.get("idempotency_key", f"abort-{uuid.uuid4().hex[:8]}"),
                    "mode": eo.get("mode", "dry-run"),
                    "brokerProvider": eo.get("broker_provider", "none"),
                    "brokerOrderId": None,
                    "brokerStatus": "NO_TRADE",
                    "slippagePips": 0.0,
                    "executedAtUtc": eo.get("executed_at_utc", now_ts),
                    "summary": abort_summary,
                }
            )
            await self.publish_audit_event(
                source="veto_abort_node",
                severity="CRITICAL",
                event_type="TRADE_ABORTED",
                summary=abort_summary,
                payload=ev.payload,
            )


def _is_ws_origin_allowed(origin: str | None, allowed: list[str]) -> bool:
    """Allow empty Origin (CLI/test clients) or explicit CORS allowlist entries."""
    if not origin or "*" in allowed:
        return True
    return origin in allowed


def create_streaming_app(
    settings: Settings | None = None,
    *,
    feed_adapter: MarketFeedAdapter | None = None,
    supabase_writer: SupabaseAsyncWriter | None = None,
    macro_enricher: MacroNewsEnricher | None = None,
) -> FastAPI:
    """Create FastAPI server exposing CORS-protected `/health` and `/ws/trading`."""
    cfg = settings or get_settings()
    allowed_origins = cfg.allowed_origins_list()
    writer = supabase_writer if supabase_writer is not None else SupabaseAsyncWriter(cfg)
    feed = feed_adapter if feed_adapter is not None else get_market_feed_adapter(cfg)
    enricher = macro_enricher if macro_enricher is not None else MacroNewsEnricher(cfg)
    hub = TradingBroadcastHub(cfg, supabase_writer=writer)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        feed_task: asyncio.Task[None] | None = None
        await writer.start()

        async def _pump_feed() -> None:
            assert feed is not None
            try:
                async for tick in feed.stream_ticks():
                    hub.feed_health = feed.health()
                    await hub.publish_tick(tick)
            finally:
                hub.feed_health = feed.health()

        if feed is not None:
            feed_task = asyncio.create_task(_pump_feed(), name="market-feed-pump")

        try:
            yield
        finally:
            if feed is not None:
                await feed.close()
            if feed_task is not None:
                feed_task.cancel()
                try:
                    await feed_task
                except asyncio.CancelledError:
                    pass
            await enricher.close()
            await writer.stop()

    app = FastAPI(
        title="XAU/USD 6-Agent Trading Stream API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    app.state.hub = hub
    app.state.supabase_writer = writer
    app.state.macro_enricher = enricher

    @app.get("/health")
    async def health() -> dict[str, Any]:
        suite = hub.strategy_suite or {}
        return {
            "status": "ok",
            "symbol": cfg.symbol,
            "paper_trading": cfg.paper_trading,
            "llm_provider": cfg.llm_provider,
            "checkpoint_backend": cfg.checkpoint_backend,
            "feed_provider": cfg.feed_provider,
            "feed_health": feed.health().model_dump(mode="json") if feed else hub.feed_health.model_dump(mode="json"),
            "supabase_enabled": writer.enabled,
            "macro_enrichment": enricher.status(),
            "strategy_engine": {
                "count": len(suite.get("signals", [])),
                "active_regime": suite.get("active_regime"),
                "dominant_direction": suite.get("dominant_direction"),
                "confluence_score": suite.get("confluence_score"),
                "weighted_confidence": suite.get("weighted_confidence"),
                "agreeing_ab_count": suite.get("agreeing_ab_count"),
                "anti_overload_blocked": suite.get("anti_overload_blocked"),
                "adr_exhaustion_warning": suite.get("adr_exhaustion_warning"),
                "sr_trap_penalized": suite.get("sr_trap_penalized"),
            },
            "allowed_origins": allowed_origins,
        }

    @app.websocket("/ws/trading")
    async def ws_trading(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        if not _is_ws_origin_allowed(origin, allowed_origins):
            await websocket.close(code=1008, reason="Origin not allowed")
            return

        await websocket.accept()
        registered = False
        try:
            while True:
                raw_msg = await websocket.receive_text()
                payload = json.loads(raw_msg)
                msg_type = payload.get("type")

                if msg_type == "ping":
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "pong",
                                "ts": _utc_now(),
                                "clientTs": payload.get("ts"),
                            }
                        )
                    )
                    continue

                if msg_type == "subscribe":
                    if not registered:
                        await hub.register(websocket)
                        registered = True
                    else:
                        await websocket.send_text(json.dumps(hub.snapshot_message()))
                    continue

                if msg_type == "run_scenario":
                    scenario_name = str(payload.get("scenario", "happy_path_bullish"))
                    scenarios = build_scenarios()
                    state = scenarios.get(scenario_name) or scenarios["happy_path_bullish"]
                    thread_id = str(payload.get("run_id") or f"dash-{uuid.uuid4().hex[:8]}")
                    if enricher.enabled:
                        enriched_macro = await enricher.enrich_macro_inputs(state.get("macro_inputs"))
                        state = {**state, "macro_inputs": enriched_macro}
                    state = {**state, "run_id": thread_id}
                    async with managed_checkpointer(cfg) as checkpointer:
                        graph = build_trading_graph(settings=cfg, checkpointer=checkpointer)
                        async for ev in stream_trading_events(graph, state, thread_id=thread_id):
                            await hub.ingest_langgraph_event(ev)
                    # Refresh 32-strategy telemetry panel to mirror scenario spot & regime
                    if "strategy_suite" not in state:
                        m15_close = float(((state.get("timeframe_data") or {}).get("M15") or {}).get("close", 2684.4))
                        drift = 0.09 if "bullish" in scenario_name else (-0.06 if "spread" in scenario_name else 0.01)
                        hub._m15_bars = _synthesize_m15_bars(anchor_price=m15_close, drift=drift)
                        refreshed = hub.suite_registry.evaluate(
                            hub._m15_bars,
                            context={"macro_inputs": state.get("macro_inputs", {})},
                            timeframe="M15",
                            timestamp_utc=_utc_now(),
                        ).to_compact_ws_payload()
                        await hub.publish_strategy_update(refreshed)
                    continue

                # Direct LangGraph run mode (legacy / programmatic API callers)
                thread_id = str(payload.get("run_id") or "ws-session")
                async with managed_checkpointer(cfg) as checkpointer:
                    graph = build_trading_graph(settings=cfg, checkpointer=checkpointer)
                    async for ev in stream_trading_events(graph, payload, thread_id=thread_id):
                        await websocket.send_text(ev.to_ws_json())
                        await hub.ingest_langgraph_event(ev)
                break
        except WebSocketDisconnect:
            return
        except Exception as exc:
            err = DashboardStreamEvent(
                event_type="stream_error",
                run_id="error",
                symbol=cfg.symbol,
                payload={"error": str(exc)},
            )
            try:
                await websocket.send_text(err.to_ws_json())
                await websocket.close(code=1011)
            except Exception:
                pass
        finally:
            if registered:
                hub.unregister(websocket)

    return app
