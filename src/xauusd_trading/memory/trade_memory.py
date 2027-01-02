"""Tamper-evident SHA-256 hash-chained audit ledger & L1->L2 outcome-weighted trade memory.

Inspired by mnemox-ai/tradememory-protocol:
- Every decision/execution event is chained with SHA-256 (`prev_hash -> entry_hash`) in SQLite.
- L1 closed trades roll up deterministically into L2 recurring setup patterns scored by
  outcome-weighted expectancy for recall before future trades.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def _compute_entry_hash(
    *,
    prev_hash: str,
    event_id: str,
    ts_utc: str,
    source: str,
    event_type: str,
    severity: str,
    summary: str,
    payload_json: str,
) -> str:
    material = _canonical_json(
        {
            "prev_hash": prev_hash,
            "event_id": event_id,
            "ts_utc": ts_utc,
            "source": source,
            "event_type": event_type,
            "severity": severity,
            "summary": summary,
            "payload_json": payload_json,
        }
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class TradeMemoryStore:
    """SQLite-backed SHA-256 audit chain + L1 trades -> L2 outcome-weighted recall store."""

    def __init__(self, db_path: str | Path = "./data/trade_memory.sqlite") -> None:
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        # Keep persistent connection so :memory: databases remain accessible across calls
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS audit_chain (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    ts_utc TEXT NOT NULL,
                    source TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS l1_trades (
                    trade_id TEXT PRIMARY KEY,
                    ts_utc TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entry_price REAL,
                    exit_price REAL,
                    realized_pnl REAL NOT NULL,
                    outcome_weight REAL NOT NULL,
                    entry_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS l2_patterns (
                    pattern_key TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    action TEXT NOT NULL,
                    sample_count INTEGER NOT NULL,
                    win_count INTEGER NOT NULL,
                    total_pnl REAL NOT NULL,
                    avg_pnl REAL NOT NULL,
                    weighted_score REAL NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def append_event(
        self,
        *,
        source: str,
        event_type: str,
        severity: str = "INFO",
        summary: str = "",
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
        ts_utc: str | None = None,
    ) -> dict[str, Any]:
        """Append an event linked to the previous SHA-256 hash and return chain metadata."""
        eid = event_id or str(uuid.uuid4())
        ts = ts_utc or datetime.now(timezone.utc).isoformat()
        payload_json = _canonical_json(payload or {})
        sev = severity.upper()

        with self._lock:
            row = self._conn.execute(
                "SELECT entry_hash FROM audit_chain ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(row["entry_hash"]) if row else GENESIS_HASH
            entry_hash = _compute_entry_hash(
                prev_hash=prev_hash,
                event_id=eid,
                ts_utc=ts,
                source=source,
                event_type=event_type,
                severity=sev,
                summary=summary,
                payload_json=payload_json,
            )
            cur = self._conn.execute(
                """
                INSERT INTO audit_chain
                    (event_id, ts_utc, source, event_type, severity, summary, payload_json, prev_hash, entry_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, ts, source, event_type, sev, summary, payload_json, prev_hash, entry_hash),
            )
            self._conn.commit()
            seq = int(cur.lastrowid or 0)

        return {
            "seq": seq,
            "event_id": eid,
            "ts_utc": ts,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
        }

    def verify_chain(self) -> tuple[bool, int, str | None]:
        """Verify full SHA-256 hash linkage from genesis through the latest row."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, event_id, ts_utc, source, event_type, severity, summary, payload_json, prev_hash, entry_hash "
                "FROM audit_chain ORDER BY seq ASC"
            ).fetchall()

        expected_prev = GENESIS_HASH
        for row in rows:
            actual_prev = str(row["prev_hash"])
            if actual_prev != expected_prev:
                return False, len(rows), f"seq={row['seq']}: prev_hash mismatch"
            recomputed = _compute_entry_hash(
                prev_hash=actual_prev,
                event_id=str(row["event_id"]),
                ts_utc=str(row["ts_utc"]),
                source=str(row["source"]),
                event_type=str(row["event_type"]),
                severity=str(row["severity"]),
                summary=str(row["summary"]),
                payload_json=str(row["payload_json"]),
            )
            if recomputed != str(row["entry_hash"]):
                return False, len(rows), f"seq={row['seq']}: entry_hash tampered"
            expected_prev = recomputed
        return True, len(rows), None

    def latest_head(self) -> dict[str, Any]:
        """Return latest chain head metadata."""
        with self._lock:
            row = self._conn.execute(
                "SELECT seq, entry_hash, ts_utc FROM audit_chain ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            count_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM audit_chain").fetchone()
        return {
            "length": int(count_row["cnt"]) if count_row else 0,
            "latest_seq": int(row["seq"]) if row else 0,
            "latest_hash": str(row["entry_hash"]) if row else GENESIS_HASH,
            "latest_ts_utc": str(row["ts_utc"]) if row else None,
        }

    def record_l1_trade(
        self,
        *,
        symbol: str,
        strategy: str,
        regime: str,
        action: str,
        realized_pnl: float,
        entry_price: float | None = None,
        exit_price: float | None = None,
        outcome_weight: float = 1.0,
        trade_id: str | None = None,
        ts_utc: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist an L1 closed trade, hash-chain it, and roll up its L2 setup pattern."""
        tid = trade_id or f"trd-{uuid.uuid4().hex[:12]}"
        ts = ts_utc or datetime.now(timezone.utc).isoformat()
        w = max(0.1, float(outcome_weight))
        chain = self.append_event(
            source="trade_memory",
            event_type="L1_TRADE_RECORDED",
            severity="INFO" if realized_pnl >= 0 else "WARN",
            summary=f"{symbol} {strategy} [{regime}] {action} PnL={realized_pnl:+.2f}",
            payload={
                "trade_id": tid,
                "symbol": symbol,
                "strategy": strategy,
                "regime": regime,
                "action": action,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "realized_pnl": realized_pnl,
                "outcome_weight": w,
                **(metadata or {}),
            },
            ts_utc=ts,
        )

        pattern_key = f"{symbol}|{strategy}|{regime}|{action}"
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO l1_trades
                    (trade_id, ts_utc, symbol, strategy, regime, action, entry_price, exit_price, realized_pnl, outcome_weight, entry_hash, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    ts,
                    symbol,
                    strategy,
                    regime,
                    action,
                    entry_price,
                    exit_price,
                    float(realized_pnl),
                    w,
                    chain["entry_hash"],
                    _canonical_json(metadata or {}),
                ),
            )
            agg = self._conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) AS wins,
                       SUM(realized_pnl) AS total_pnl,
                       SUM(realized_pnl * outcome_weight) AS wpnl,
                       SUM(outcome_weight) AS wsum
                FROM l1_trades
                WHERE symbol = ? AND strategy = ? AND regime = ? AND action = ?
                """,
                (symbol, strategy, regime, action),
            ).fetchone()
            cnt = int(agg["cnt"] or 0)
            wins = int(agg["wins"] or 0)
            total_pnl = float(agg["total_pnl"] or 0.0)
            avg_pnl = total_pnl / max(cnt, 1)
            wsum = float(agg["wsum"] or 1.0)
            win_rate = wins / max(cnt, 1)
            # Outcome-weighted score combining win-rate edge and weighted average PnL
            weighted_score = round((win_rate - 0.5) * 2.0 + (float(agg["wpnl"] or 0.0) / wsum) / 100.0, 4)

            self._conn.execute(
                """
                INSERT OR REPLACE INTO l2_patterns
                    (pattern_key, symbol, strategy, regime, action, sample_count, win_count, total_pnl, avg_pnl, weighted_score, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pattern_key,
                    symbol,
                    strategy,
                    regime,
                    action,
                    cnt,
                    wins,
                    round(total_pnl, 4),
                    round(avg_pnl, 4),
                    weighted_score,
                    ts,
                ),
            )
            self._conn.commit()

        return {
            "trade_id": tid,
            "pattern_key": pattern_key,
            "entry_hash": chain["entry_hash"],
            "prev_hash": chain["prev_hash"],
            "weighted_score": weighted_score,
        }

    def recall_patterns(
        self,
        *,
        symbol: str | None = None,
        strategy: str | None = None,
        regime: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Recall L2 recurring setup patterns ordered by outcome-weighted score."""
        clauses: list[str] = []
        params: list[Any] = []
        if symbol:
            clauses.append("symbol = ?")
            params.append(symbol)
        if strategy:
            clauses.append("strategy = ?")
            params.append(strategy)
        if regime:
            clauses.append("regime = ?")
            params.append(regime)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM l2_patterns {where} ORDER BY weighted_score DESC, sample_count DESC LIMIT ?"
        params.append(max(1, limit))

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def summary(self) -> dict[str, Any]:
        """Return compact non-secret health summary for /health and telemetry."""
        head = self.latest_head()
        with self._lock:
            l1_cnt = self._conn.execute("SELECT COUNT(*) AS cnt FROM l1_trades").fetchone()
            l2_cnt = self._conn.execute("SELECT COUNT(*) AS cnt FROM l2_patterns").fetchone()
        return {
            "audit_chain_length": head["length"],
            "latest_hash": head["latest_hash"][:16],
            "l1_trades": int(l1_cnt["cnt"]) if l1_cnt else 0,
            "l2_patterns": int(l2_cnt["cnt"]) if l2_cnt else 0,
        }
