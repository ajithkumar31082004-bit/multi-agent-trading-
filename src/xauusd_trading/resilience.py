"""Per-node timeout, retry with exponential backoff, and audit logging utilities."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from typing import Any

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.schemas import AuditEntry, NodeStatus, TradingState


def make_audit_entry(
    node: str,
    status: NodeStatus,
    summary: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a validated JSON-serializable audit log entry."""
    entry = AuditEntry(
        node=node,
        status=status,
        summary=summary,
        details=details or {},
    )
    return entry.model_dump(mode="json")


NodeFn = Callable[[TradingState], Awaitable[dict[str, Any]]]


def with_timeout_and_retry(
    node_name: str,
    *,
    settings: Settings | None = None,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
    base_delay_seconds: float | None = None,
    fallback_factory: Callable[[Exception], dict[str, Any]] | None = None,
) -> Callable[[NodeFn], NodeFn]:
    """Wrap an async LangGraph node with per-attempt timeout and exponential backoff retries.

    Retry audit entries are preserved and prepended to the returned `audit_log` so
    dashboard consumers can observe transient failures and recovery in real time.
    """

    def decorator(fn: NodeFn) -> NodeFn:
        @functools.wraps(fn)
        async def wrapper(state: TradingState) -> dict[str, Any]:
            cfg = settings or get_settings()
            timeout = timeout_seconds if timeout_seconds is not None else cfg.node_timeout_seconds
            retries = max_retries if max_retries is not None else cfg.node_max_retries
            base_delay = (
                base_delay_seconds if base_delay_seconds is not None else cfg.node_retry_base_delay_seconds
            )

            retry_logs: list[dict[str, Any]] = []
            last_exc: Exception | None = None

            for attempt in range(1, retries + 2):
                try:
                    result = await asyncio.wait_for(fn(state), timeout=timeout)
                    if retry_logs:
                        existing = list(result.get("audit_log", []))
                        result = {**result, "audit_log": retry_logs + existing}
                    return result
                except (TimeoutError, asyncio.TimeoutError, Exception) as exc:
                    last_exc = exc
                    if attempt <= retries:
                        delay = base_delay * (2 ** (attempt - 1))
                        retry_logs.append(
                            make_audit_entry(
                                node=node_name,
                                status=NodeStatus.RETRY,
                                summary=(
                                    f"Attempt {attempt}/{retries + 1} failed ({type(exc).__name__}: {exc}). "
                                    f"Retrying in {delay:.2f}s."
                                ),
                                details={"attempt": attempt, "delay_seconds": delay},
                            )
                        )
                        if delay > 0:
                            await asyncio.sleep(delay)
                        continue
                    break

            assert last_exc is not None
            error_entry = make_audit_entry(
                node=node_name,
                status=NodeStatus.ERROR,
                summary=f"Node exhausted all {retries + 1} attempts: {type(last_exc).__name__}: {last_exc}",
                details={"attempts": retries + 1, "error_type": type(last_exc).__name__},
            )
            if fallback_factory is not None:
                fallback = fallback_factory(last_exc)
                existing = list(fallback.get("audit_log", []))
                return {**fallback, "audit_log": retry_logs + [error_entry] + existing}

            return {
                "audit_log": retry_logs + [error_entry],
                "final_status": "ERROR",
            }

        return wrapper

    return decorator
