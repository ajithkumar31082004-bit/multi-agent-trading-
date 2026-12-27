#!/usr/bin/env python3
"""Runnable end-to-end paper-trading harness with real-time WebSocket JSON streaming."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from xauusd_trading.config import Settings
from xauusd_trading.graph import build_trading_graph, managed_checkpointer
from xauusd_trading.mocks import build_scenarios
from xauusd_trading.streaming import stream_trading_events


async def main() -> None:
    settings = Settings(
        paper_trading=True,
        broker_provider="paper",
        llm_provider="mock",
        checkpoint_backend="memory",
    )
    scenarios = build_scenarios()
    summary_rows: list[tuple[str, str, str, str, str]] = []

    print("=" * 92)
    print("6-AGENT XAU/USD LANGGRAPH TRADING SYSTEM — PAPER TRADING HARNESS")
    print("=" * 92)

    async with managed_checkpointer(settings) as checkpointer:
        graph = build_trading_graph(settings=settings, checkpointer=checkpointer)

        for name, state in scenarios.items():
            print(f"\n>>> Scenario: {name} (run_id={state['run_id']})")
            final_status = "UNKNOWN"
            veto_triggers = "-"
            order_summary = "-"
            event_count = 0

            async for ws_event in stream_trading_events(graph, state, thread_id=state["run_id"]):
                event_count += 1
                # Print compact WebSocket JSON lines for key lifecycle events
                if ws_event.event_type in {
                    "veto_passed",
                    "veto_triggered",
                    "order_processed",
                    "trade_aborted",
                }:
                    compact = json.loads(ws_event.to_ws_json())
                    print(
                        f"  [WS] {compact['event_type']:<16} node={str(compact['node']):<25} "
                        f"ts={compact['timestamp_utc']}"
                    )

                if ws_event.event_type == "run_completed":
                    p = ws_event.payload
                    final_status = p.get("final_status", "UNKNOWN")
                    veto = p.get("veto_gate_result") or {}
                    triggers = veto.get("triggered_by") or []
                    veto_triggers = ",".join(triggers) if triggers else "PASSED"
                    order = p.get("execution_order") or {}
                    if order.get("broker_status") in {"FILLED", "ACCEPTED"}:
                        order_summary = (
                            f"{order['action']} {order['lot_size']:.2f} lots @ {order['entry']:.2f} "
                            f"(SL={order['stop_loss']:.2f} TP={order['take_profit']:.2f})"
                        )
                    else:
                        order_summary = order.get("broker_status", "NO_TRADE")

            summary_rows.append((name, final_status, veto_triggers, order_summary, str(event_count)))

    print("\n" + "=" * 92)
    print(f"{'SCENARIO':<28} {'STATUS':<10} {'VETO GATE':<28} {'EVENTS':<7} ORDER")
    print("-" * 92)
    for name, status, veto, order, events in summary_rows:
        print(f"{name:<28} {status:<10} {veto:<28} {events:<7} {order}")
    print("=" * 92)


if __name__ == "__main__":
    asyncio.run(main())
