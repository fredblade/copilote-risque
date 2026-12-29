"""Alerts, investigations and analyst decisions (the operational database)."""

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    transaction_id TEXT PRIMARY KEY, customer_id TEXT, occurred_at TEXT, amount REAL,
    probability REAL, status TEXT NOT NULL DEFAULT 'ouverte');
CREATE TABLE IF NOT EXISTS investigations (
    id INTEGER PRIMARY KEY, transaction_id TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY, transaction_id TEXT NOT NULL, decision TEXT NOT NULL,
    justification TEXT NOT NULL, analyst TEXT NOT NULL, decided_at TEXT NOT NULL);
-- The audit trail is append-only.
CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON decisions
    BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON decisions
    BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;
"""

STATUS_FOR_DECISION = {
    "fraude_confirmee": "fraude",
    "legitime": "legitime",
    "information_demandee": "en_attente",
}


class AppStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def add_alerts(self, alerts: Iterable[tuple[str, str, str, float, float]]) -> None:
        with closing(self._connect()) as db, db:
            db.executemany(
                "INSERT OR IGNORE INTO alerts "
                "(transaction_id, customer_id, occurred_at, amount, probability) "
                "VALUES (?, ?, ?, ?, ?)",
                alerts,
            )

    def alerts(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT * FROM alerts"
        params: tuple[Any, ...] = ()
        if status:
            sql, params = sql + " WHERE status = ?", (status,)
        # Highest expected loss first: probability alone would bury large amounts.
        sql += " ORDER BY probability * amount DESC LIMIT ?"
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(sql, (*params, limit))]

    def alert(self, transaction_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM alerts WHERE transaction_id = ?", (transaction_id,)
            ).fetchone()
        return dict(row) if row else None

    def save_investigation(self, transaction_id: str, payload: dict[str, Any]) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO investigations (transaction_id, payload) VALUES (?, ?)",
                (transaction_id, json.dumps(payload, ensure_ascii=False)),
            )

    def investigation(self, transaction_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT payload FROM investigations WHERE transaction_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (transaction_id,),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def decide(self, transaction_id: str, decision: str, justification: str, analyst: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: UP017
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO decisions "
                "(transaction_id, decision, justification, analyst, decided_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (transaction_id, decision, justification, analyst, now),
            )
            db.execute(
                "UPDATE alerts SET status = ? WHERE transaction_id = ?",
                (STATUS_FOR_DECISION[decision], transaction_id),
            )

    def decisions(self, transaction_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT decision, justification, analyst, decided_at FROM decisions "
                "WHERE transaction_id = ? ORDER BY id",
                (transaction_id,),
            )
            return [dict(row) for row in rows]
