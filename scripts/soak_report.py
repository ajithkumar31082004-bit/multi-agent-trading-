#!/usr/bin/env python3
"""Read-only soak-test health & metrics reporter for the XAU/USD 6-agent system.

Checks the live FastAPI /health endpoint and, when Supabase credentials are available
via environment variables (or --env-file), queries read-only PostgREST aggregates
for public.audit_logs, public.execution_orders, public.agent_snapshots, and
public.veto_gate_state.

Uses only the Python standard library and never prints or logs secret keys.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_HEALTH_URL = "https://13-203-214-206.sslip.io/health"
DEFAULT_HOURS = 24
DEFAULT_ROW_LIMIT = 1000
ALLOWED_ENV_KEYS = {
    "SOAK_HEALTH_URL",
    "SUPABASE_URL",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
}


def load_env_subset(env_path: Path | None) -> dict[str, str]:
    """Read only allowlisted keys from a .env file without evaluating shell syntax."""
    values: dict[str, str] = {}
    if env_path is None or not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key not in ALLOWED_ENV_KEYS:
            continue
        cleaned = val.strip().strip('"').strip("'")
        if cleaned:
            values[key] = cleaned
    return values


def resolve_config(
    *,
    health_url_arg: str | None,
    env_file: Path | None,
) -> tuple[str, str, str]:
    """Return (health_url, supabase_url, supabase_backend_key)."""
    file_vals = load_env_subset(env_file)

    def pick(name: str) -> str:
        return (os.environ.get(name) or file_vals.get(name) or "").strip()

    health_url = (health_url_arg or pick("SOAK_HEALTH_URL") or DEFAULT_HEALTH_URL).strip()
    supabase_url = pick("SUPABASE_URL").rstrip("/")
    supabase_key = pick("SUPABASE_SECRET_KEY") or pick("SUPABASE_SERVICE_ROLE_KEY")
    return health_url, supabase_url, supabase_key


def build_supabase_headers(backend_key: str) -> dict[str, str]:
    """Build PostgREST read-only headers matching SupabaseAsyncWriter auth semantics."""
    headers = {
        "apikey": backend_key,
        "Accept": "application/json",
    }
    if not backend_key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {backend_key}"
    return headers


def _http_get_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 10.0) -> Any:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_supabase_rows(
    supabase_url: str,
    backend_key: str,
    table: str,
    params: dict[str, str],
    *,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(params, safe="(),.*:")
    url = f"{supabase_url}/rest/v1/{table}?{query}"
    data = _http_get_json(url, headers=build_supabase_headers(backend_key), timeout=timeout)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def summarize_audit_logs(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate severities, event types, veto rules, and observed spread stats."""
    severities: Counter[str] = Counter()
    event_types: Counter[str] = Counter()
    veto_rules: Counter[str] = Counter()
    spreads: list[float] = []

    for row in rows:
        sev = str(row.get("severity") or "UNKNOWN").upper()
        severities[sev] += 1
        evt = str(row.get("event_type") or "UNKNOWN")
        event_types[evt] += 1

        payload = row.get("payload")
        if not isinstance(payload, dict):
            payload = {}

        evt_upper = evt.upper()
        if sev == "VETO" or ("VETO" in evt_upper and "PASSED" not in evt_upper):
            rules = payload.get("triggered_rules") or payload.get("triggered_by")
            if isinstance(rules, list) and rules:
                for rule in rules:
                    veto_rules[str(rule)] += 1
            elif payload.get("rule_id"):
                veto_rules[str(payload["rule_id"])] += 1
            else:
                veto_rules[evt] += 1

        raw_spread = payload.get("spread_pips")
        if raw_spread is None:
            raw_spread = payload.get("spread")
        if isinstance(raw_spread, (int, float)) and not isinstance(raw_spread, bool) and raw_spread >= 0:
            spreads.append(float(raw_spread))

    veto_total = severities.get("VETO", 0)
    total = len(rows)
    return {
        "total_events": total,
        "by_severity": dict(severities.most_common()),
        "top_event_types": dict(event_types.most_common(8)),
        "veto_events": veto_total,
        "veto_share_pct": round((veto_total / total) * 100.0, 2) if total else 0.0,
        "veto_rules": dict(veto_rules.most_common()),
        "spread_samples": len(spreads),
        "spread_avg_pips": round(sum(spreads) / len(spreads), 2) if spreads else None,
        "spread_max_pips": round(max(spreads), 2) if spreads else None,
    }


def summarize_orders(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate execution orders by action, broker status, mode, and lot volume."""
    actions: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    modes: Counter[str] = Counter()
    total_lots = 0.0

    for row in rows:
        actions[str(row.get("action") or "UNKNOWN").upper()] += 1
        statuses[str(row.get("broker_status") or "UNKNOWN").upper()] += 1
        modes[str(row.get("mode") or "unknown").lower()] += 1
        lot = row.get("lot_size")
        if isinstance(lot, (int, float)) and not isinstance(lot, bool) and lot > 0:
            total_lots += float(lot)

    return {
        "total_orders": len(rows),
        "by_action": dict(actions.most_common()),
        "by_status": dict(statuses.most_common()),
        "by_mode": dict(modes.most_common()),
        "total_lots": round(total_lots, 2),
    }


def collect_report(
    *,
    health_url: str,
    supabase_url: str,
    supabase_key: str,
    hours: int = DEFAULT_HOURS,
    limit: int = DEFAULT_ROW_LIMIT,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Gather backend health and optional Supabase soak-test aggregates."""
    now = datetime.now(timezone.utc)
    since_iso = (now - timedelta(hours=max(1, hours))).strftime("%Y-%m-%dT%H:%M:%SZ")

    report: dict[str, Any] = {
        "generated_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_hours": max(1, hours),
        "since_utc": since_iso,
        "health_url": health_url,
        "health": None,
        "health_error": None,
        "supabase_queried": False,
        "supabase_error": None,
        "veto_gate_state": None,
        "agent_snapshots": [],
        "audit_summary": None,
        "orders_summary": None,
        "notes": [],
    }

    try:
        report["health"] = _http_get_json(health_url, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        report["health_error"] = f"{type(exc).__name__}: {exc}"

    if not supabase_url or not supabase_key:
        report["notes"].append(
            "Supabase credentials not set (SUPABASE_URL + SUPABASE_SECRET_KEY); skipped DB metrics."
        )
        return report

    try:
        audit_rows = _fetch_supabase_rows(
            supabase_url,
            supabase_key,
            "audit_logs",
            {
                "select": "seq,ts,source,severity,event_type,payload",
                "ts": f"gte.{since_iso}",
                "order": "seq.desc",
                "limit": str(limit),
            },
            timeout=timeout,
        )
        order_rows = _fetch_supabase_rows(
            supabase_url,
            supabase_key,
            "execution_orders",
            {
                "select": "id,action,broker_status,mode,lot_size,rr_ratio,created_at",
                "created_at": f"gte.{since_iso}",
                "order": "created_at.desc",
                "limit": str(limit),
            },
            timeout=timeout,
        )
        veto_rows = _fetch_supabase_rows(
            supabase_url,
            supabase_key,
            "veto_gate_state",
            {
                "select": "status,rule_id,reason,triggered_by,threshold,observed_value,updated_at",
                "limit": "1",
            },
            timeout=timeout,
        )
        agent_rows = _fetch_supabase_rows(
            supabase_url,
            supabase_key,
            "agent_snapshots",
            {
                "select": "id,name,status,confidence,latency_ms,updated_at",
                "order": "id.asc",
                "limit": "20",
            },
            timeout=timeout,
        )

        report["supabase_queried"] = True
        report["audit_summary"] = summarize_audit_logs(audit_rows)
        report["orders_summary"] = summarize_orders(order_rows)
        report["veto_gate_state"] = veto_rows[0] if veto_rows else None
        report["agent_snapshots"] = agent_rows
        if len(audit_rows) >= limit:
            report["notes"].append(f"audit_logs capped at latest {limit} rows in window.")
        if len(order_rows) >= limit:
            report["notes"].append(f"execution_orders capped at latest {limit} rows in window.")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        report["supabase_error"] = f"{type(exc).__name__}: {exc}"

    return report


def format_text_report(report: dict[str, Any]) -> str:
    """Format the soak report as concise terminal text."""
    lines = [
        f"XAU/USD Paper Soak-Test Report ({report['generated_at_utc']}, window={report['window_hours']}h)",
        f"Health URL: {report['health_url']}",
    ]

    health = report.get("health")
    if isinstance(health, dict):
        fh = health.get("feed_health") if isinstance(health.get("feed_health"), dict) else {}
        lines.extend(
            [
                (
                    f"Backend: status={health.get('status')} "
                    f"paper_trading={health.get('paper_trading')} "
                    f"llm={health.get('llm_provider')} "
                    f"supabase_enabled={health.get('supabase_enabled')}"
                ),
                (
                    f"Feed: provider={health.get('feed_provider')} "
                    f"connected={fh.get('connected')} "
                    f"stale_dropped={fh.get('stale_ticks_dropped')} "
                    f"reconnects={fh.get('reconnect_count')} "
                    f"last_tick={fh.get('last_tick_utc')}"
                ),
            ]
        )
    else:
        lines.append(f"Backend: ERROR ({report.get('health_error') or 'no response'})")

    if report.get("supabase_error"):
        lines.append(f"Supabase: ERROR ({report['supabase_error']})")
    elif report.get("supabase_queried"):
        vg = report.get("veto_gate_state")
        if isinstance(vg, dict):
            lines.append(
                f"Veto Gate: status={vg.get('status')} rule={vg.get('rule_id') or '-'} "
                f"updated_at={vg.get('updated_at')}"
            )
        audit = report.get("audit_summary") or {}
        lines.append(
            f"Audit Logs ({report['window_hours']}h): total={audit.get('total_events', 0)} "
            f"veto={audit.get('veto_events', 0)} ({audit.get('veto_share_pct', 0.0)}%) "
            f"by_severity={audit.get('by_severity', {})}"
        )
        if audit.get("veto_rules"):
            lines.append(f"  Veto rules: {audit['veto_rules']}")
        if audit.get("spread_samples"):
            lines.append(
                f"  Spread pips (n={audit['spread_samples']}): "
                f"avg={audit['spread_avg_pips']} max={audit['spread_max_pips']}"
            )

        orders = report.get("orders_summary") or {}
        lines.append(
            f"Execution Orders ({report['window_hours']}h): total={orders.get('total_orders', 0)} "
            f"lots={orders.get('total_lots', 0.0)} "
            f"by_action={orders.get('by_action', {})} "
            f"by_status={orders.get('by_status', {})}"
        )

        agents = report.get("agent_snapshots") or []
        if agents:
            agent_bits = [f"{a.get('id')}={a.get('status')}" for a in agents]
            lines.append(f"Agents ({len(agents)}): " + ", ".join(agent_bits))

    for note in report.get("notes") or []:
        lines.append(f"Note: {note}")

    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only XAU/USD soak-test health & Supabase metrics reporter."
    )
    parser.add_argument(
        "--health-url",
        default=None,
        help=f"Backend /health URL (default: $SOAK_HEALTH_URL or {DEFAULT_HEALTH_URL})",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Optional .env file to load SUPABASE_URL / SUPABASE_SECRET_KEY safely.",
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=DEFAULT_HOURS,
        help="Lookback window in hours for Supabase metrics (default: 24).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_ROW_LIMIT,
        help="Max rows fetched per Supabase table (default: 1000).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON instead of plain text.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    health_url, supabase_url, supabase_key = resolve_config(
        health_url_arg=args.health_url,
        env_file=args.env_file,
    )
    report = collect_report(
        health_url=health_url,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        hours=args.hours,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_text_report(report))

    health_ok = isinstance(report.get("health"), dict) and report["health"].get("status") == "ok"
    return 0 if health_ok and not report.get("supabase_error") else 1


if __name__ == "__main__":
    sys.exit(main())
