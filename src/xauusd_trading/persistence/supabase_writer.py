"""Non-blocking async batched Supabase PostgREST writer for audit logs and live state snapshots."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from xauusd_trading.config import Settings

logger = logging.getLogger(__name__)


class SupabaseAsyncWriter:
    """Queues audit logs & state snapshots and flushes asynchronously to Supabase PostgREST.

    Ensures database network latency never blocks the FastAPI WebSocket broadcast loop.
    Operates as a clean no-op when SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is unset.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        batch_size: int = 25,
        flush_interval_seconds: float = 0.5,
        max_queue_size: int = 5000,
    ) -> None:
        self.settings = settings
        self.url = (settings.supabase_url or "").rstrip("/")
        self.backend_key = settings.effective_supabase_backend_key()
        self.enabled = bool(self.url and self.backend_key)
        self.batch_size = batch_size
        self.flush_interval_seconds = flush_interval_seconds

        self._audit_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_queue_size)
        self._orders_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_queue_size)
        self._agent_updates: dict[str, dict[str, Any]] = {}
        self._latest_veto: dict[str, Any] | None = None
        self._worker_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._client: httpx.AsyncClient | None = None
        self._dropped_events = 0

    def _headers(self, *, upsert: bool = False, ignore_duplicates: bool = False) -> dict[str, str]:
        headers = {
            "apikey": self.backend_key,
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }
        # New opaque Supabase keys (sb_secret_ / sb_publishable_) are NOT JWTs and must
        # only be sent on `apikey`. Legacy JWT service_role keys also use Bearer auth.
        if not self.backend_key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {self.backend_key}"
        if ignore_duplicates:
            # ON CONFLICT DO NOTHING: safe for append-only tables with UPDATE/DELETE triggers
            headers["Prefer"] = "resolution=ignore-duplicates,return=minimal"
        elif upsert:
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
        return headers

    def enqueue_audit_event(self, event: dict[str, Any]) -> None:
        """Non-blocking enqueue of an append-only audit log row."""
        if not self.enabled:
            return
        row = {
            "ts": event.get("timestamp") or event.get("ts"),
            "source": str(event.get("source", "system")),
            "severity": str(event.get("severity", "INFO")).upper(),
            "event_type": str(event.get("eventType") or event.get("event_type") or "SYSTEM"),
            "summary": str(event.get("summary", "")),
            "payload": event.get("payload") or {},
        }
        try:
            self._audit_queue.put_nowait(row)
        except asyncio.QueueFull:
            self._dropped_events += 1
            logger.warning("Supabase audit queue full; dropped event (total=%d).", self._dropped_events)

    def enqueue_execution_order(self, order: dict[str, Any]) -> None:
        """Non-blocking enqueue of an append-only public.execution_orders row."""
        if not self.enabled:
            return
        idempotency_key = str(order.get("idempotencyKey") or order.get("idempotency_key") or "").strip()
        if not idempotency_key:
            logger.warning("Skipped Supabase execution_orders enqueue: missing idempotency_key.")
            return
        row = {
            "idempotency_key": idempotency_key,
            "symbol": str(order.get("symbol", "XAU/USD")),
            "action": str(order.get("action", "HOLD")),
            "order_type": str(order.get("orderType") or order.get("order_type") or "NONE"),
            "entry_price": order.get("entry") if "entry" in order else order.get("entry_price"),
            "stop_loss": order.get("stopLoss") if "stopLoss" in order else order.get("stop_loss"),
            "take_profit": order.get("takeProfit") if "takeProfit" in order else order.get("take_profit"),
            "atr_buffer_usd": (
                order.get("atrBufferUsd") if "atrBufferUsd" in order else order.get("atr_buffer_usd")
            ),
            "lot_size": float(
                order.get("lotSize") if "lotSize" in order else order.get("lot_size", 0.0)
            ),
            "rr_ratio": order.get("rrRatio") if "rrRatio" in order else order.get("rr_ratio"),
            "risk_pct": order.get("riskPct") if "riskPct" in order else order.get("risk_pct"),
            "mode": str(order.get("mode", "dry-run")),
            "broker_provider": str(
                order.get("brokerProvider") or order.get("broker_provider") or "paper"
            ),
            "broker_order_id": (
                order.get("brokerOrderId") if "brokerOrderId" in order else order.get("broker_order_id")
            ),
            "broker_status": str(
                order.get("brokerStatus") or order.get("broker_status") or "NO_TRADE"
            ),
            "slippage_pips": float(
                order.get("slippagePips") if "slippagePips" in order else order.get("slippage_pips", 0.0)
            ),
            "summary": str(order.get("summary", "")),
        }
        try:
            self._orders_queue.put_nowait(row)
        except asyncio.QueueFull:
            self._dropped_events += 1
            logger.warning("Supabase execution_orders queue full; dropped order (total=%d).", self._dropped_events)

    def enqueue_agent_snapshot(self, agent: dict[str, Any]) -> None:
        """Coalesces rapid agent status updates by agent id before batch upsert."""
        if not self.enabled:
            return
        agent_id = str(agent["id"])
        self._agent_updates[agent_id] = {
            "id": agent_id,
            "name": str(agent.get("name", agent_id)),
            "role": str(agent.get("role", "Market Data")),
            "status": str(agent.get("status", "IDLE")),
            "confidence": agent.get("confidence"),
            "last_message": str(agent.get("lastMessage") or agent.get("last_message") or ""),
            "latency_ms": agent.get("latencyMs") if "latencyMs" in agent else agent.get("latency_ms"),
            "updated_at": str(agent.get("updatedAt") or agent.get("updated_at")),
        }

    def enqueue_veto_state(self, veto: dict[str, Any]) -> None:
        """Coalesces single-row veto gate state updates before upsert."""
        if not self.enabled:
            return
        self._latest_veto = {
            "id": True,
            "active": bool(veto.get("active", True)),
            "status": str(veto.get("status", "OPEN")),
            "rule_id": veto.get("ruleId") or veto.get("rule_id"),
            "reason": veto.get("reason"),
            "triggered_by": veto.get("triggeredBy") or veto.get("triggered_by"),
            "threshold": veto.get("threshold"),
            "observed_value": veto.get("observedValue") or veto.get("observed_value"),
            "cooldown_until": veto.get("cooldownUntil") or veto.get("cooldown_until"),
            "updated_at": str(veto.get("updatedAt") or veto.get("updated_at")),
        }

    async def start(self) -> None:
        if not self.enabled or self._worker_task is not None:
            return
        self._stop_event.clear()
        self._client = httpx.AsyncClient(timeout=10.0)
        self._worker_task = asyncio.create_task(self._run_loop(), name="supabase-async-writer")

    async def stop(self) -> None:
        if self._worker_task is None:
            return
        self._stop_event.set()
        await self._worker_task
        self._worker_task = None
        await self.flush_once()
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.flush_interval_seconds)
            except TimeoutError:
                pass
            await self.flush_once()

    async def flush_once(self) -> None:
        if not self.enabled:
            return
        client = self._client
        own_client = False
        if client is None:
            client = httpx.AsyncClient(timeout=10.0)
            own_client = True

        try:
            # 1. Batch insert append-only audit logs
            batch: list[dict[str, Any]] = []
            while len(batch) < self.batch_size:
                try:
                    batch.append(self._audit_queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            if batch:
                resp = await client.post(
                    f"{self.url}/rest/v1/audit_logs",
                    headers=self._headers(upsert=False),
                    json=batch,
                )
                if resp.status_code >= 400:
                    logger.warning("Supabase audit_logs insert failed (%s): %s", resp.status_code, resp.text[:200])

            # 2. Upsert coalesced agent snapshots
            if self._agent_updates:
                rows = list(self._agent_updates.values())
                self._agent_updates.clear()
                resp = await client.post(
                    f"{self.url}/rest/v1/agent_snapshots?on_conflict=id",
                    headers=self._headers(upsert=True),
                    json=rows,
                )
                if resp.status_code >= 400:
                    logger.warning("Supabase agent_snapshots upsert failed (%s): %s", resp.status_code, resp.text[:200])

            # 3. Upsert single-row veto gate state
            if self._latest_veto is not None:
                veto_row = self._latest_veto
                self._latest_veto = None
                resp = await client.post(
                    f"{self.url}/rest/v1/veto_gate_state?on_conflict=id",
                    headers=self._headers(upsert=True),
                    json=[veto_row],
                )
                if resp.status_code >= 400:
                    logger.warning("Supabase veto_gate_state upsert failed (%s): %s", resp.status_code, resp.text[:200])

            # 4. Batch insert append-only execution orders (ignore duplicates on idempotency_key)
            order_batch: list[dict[str, Any]] = []
            while len(order_batch) < self.batch_size:
                try:
                    order_batch.append(self._orders_queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            if order_batch:
                resp = await client.post(
                    f"{self.url}/rest/v1/execution_orders?on_conflict=idempotency_key",
                    headers=self._headers(ignore_duplicates=True),
                    json=order_batch,
                )
                if resp.status_code >= 400:
                    logger.warning(
                        "Supabase execution_orders insert failed (%s): %s",
                        resp.status_code,
                        resp.text[:200],
                    )
        except Exception as exc:
            logger.warning("Supabase flush error: %s", exc)
        finally:
            if own_client:
                await client.aclose()
