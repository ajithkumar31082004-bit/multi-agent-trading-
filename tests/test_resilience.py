"""Unit tests for per-node timeout, retry backoff, and error audit logging."""

from __future__ import annotations

import asyncio

from xauusd_trading.resilience import make_audit_entry, with_timeout_and_retry
from xauusd_trading.schemas import NodeStatus


async def test_retry_recovers_and_records_audit_logs():
    attempts = 0

    @with_timeout_and_retry("flaky_node", timeout_seconds=1.0, max_retries=2, base_delay_seconds=0.0)
    async def flaky_node(state):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise RuntimeError("transient LLM 503")
        return {"audit_log": [make_audit_entry("flaky_node", NodeStatus.OK, "recovered")]}

    out = await flaky_node({})
    assert attempts == 2
    assert len(out["audit_log"]) == 2
    assert out["audit_log"][0]["status"] == "retry"
    assert out["audit_log"][1]["status"] == "ok"


async def test_timeout_exhaustion_returns_error_status():
    @with_timeout_and_retry("slow_node", timeout_seconds=0.02, max_retries=1, base_delay_seconds=0.0)
    async def slow_node(state):
        await asyncio.sleep(0.5)
        return {}

    out = await slow_node({})
    assert out["final_status"] == "ERROR"
    assert out["audit_log"][-1]["status"] == "error"
