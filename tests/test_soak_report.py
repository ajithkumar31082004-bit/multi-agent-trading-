"""Unit tests for the read-only scripts/soak_report.py helper."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_soak_report():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "soak_report.py"
    spec = importlib.util.spec_from_file_location("soak_report", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_supabase_headers_opaque_vs_jwt():
    mod = _load_soak_report()

    opaque = mod.build_supabase_headers("sb_secret_test123")
    assert opaque["apikey"] == "sb_secret_test123"
    assert "Authorization" not in opaque

    legacy = mod.build_supabase_headers("eyJhbGciOiJIUzI1NiJ9.legacy")
    assert legacy["apikey"] == "eyJhbGciOiJIUzI1NiJ9.legacy"
    assert legacy["Authorization"] == "Bearer eyJhbGciOiJIUzI1NiJ9.legacy"


def test_summarize_audit_logs_and_orders():
    mod = _load_soak_report()

    audit_summary = mod.summarize_audit_logs(
        [
            {
                "severity": "INFO",
                "event_type": "VETO_PASSED",
                "payload": {"spread_pips": 1.8},
            },
            {
                "severity": "VETO",
                "event_type": "TRADE_ABORTED",
                "payload": {
                    "triggered_rules": ["SPREAD_LIQUIDITY_VETO", "NEWS_BLACKOUT_VETO"],
                    "spread_pips": 4.2,
                },
            },
            {
                "severity": "INFO",
                "event_type": "ORDER_FILLED",
                "payload": {"spread": 2.4},
            },
        ]
    )
    assert audit_summary["total_events"] == 3
    assert audit_summary["veto_events"] == 1
    assert audit_summary["veto_share_pct"] == 33.33
    assert audit_summary["veto_rules"] == {
        "SPREAD_LIQUIDITY_VETO": 1,
        "NEWS_BLACKOUT_VETO": 1,
    }
    assert audit_summary["spread_samples"] == 3
    assert audit_summary["spread_avg_pips"] == 2.8
    assert audit_summary["spread_max_pips"] == 4.2

    orders_summary = mod.summarize_orders(
        [
            {"action": "BUY", "broker_status": "FILLED", "mode": "dry-run", "lot_size": 1.25},
            {"action": "HOLD", "broker_status": "NO_TRADE", "mode": "dry-run", "lot_size": 0},
        ]
    )
    assert orders_summary["total_orders"] == 2
    assert orders_summary["by_action"] == {"BUY": 1, "HOLD": 1}
    assert orders_summary["by_status"] == {"FILLED": 1, "NO_TRADE": 1}
    assert orders_summary["by_mode"] == {"dry-run": 2}
    assert orders_summary["total_lots"] == 1.25


def test_load_env_subset_and_format_text_report(tmp_path: Path):
    mod = _load_soak_report()
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# comment",
                "SUPABASE_URL=https://example.supabase.co/",
                "SUPABASE_SECRET_KEY='sb_secret_unit'",
                "OPENAI_API_KEY=should_be_ignored",
            ]
        ),
        encoding="utf-8",
    )
    parsed = mod.load_env_subset(env_file)
    assert parsed == {
        "SUPABASE_URL": "https://example.supabase.co/",
        "SUPABASE_SECRET_KEY": "sb_secret_unit",
    }

    text = mod.format_text_report(
        {
            "generated_at_utc": "2026-12-28T02:05:00Z",
            "window_hours": 24,
            "health_url": "https://13-203-214-206.sslip.io/health",
            "health": {
                "status": "ok",
                "paper_trading": True,
                "llm_provider": "mock",
                "supabase_enabled": False,
                "feed_provider": "none",
                "feed_health": {
                    "connected": False,
                    "stale_ticks_dropped": 0,
                    "reconnect_count": 0,
                    "last_tick_utc": None,
                },
            },
            "supabase_queried": False,
            "supabase_error": None,
            "notes": ["Supabase credentials not set; skipped DB metrics."],
        }
    )
    assert "status=ok" in text
    assert "paper_trading=True" in text
    assert "Supabase credentials not set" in text
