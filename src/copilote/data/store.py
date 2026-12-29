"""SQLite persistence for the synthetic dataset."""

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import astuple, fields
from pathlib import Path
from typing import Any

from copilote.data.generator import Dataset
from copilote.domain import Customer, Merchant, Transaction

TABLES: dict[str, type] = {
    "customers": Customer,
    "merchants": Merchant,
    "transactions": Transaction,
}
KEYS = {"customers": "customer_id", "merchants": "merchant_id", "transactions": "transaction_id"}


def _create(connection: sqlite3.Connection, table: str, rows: Iterable[Any]) -> None:
    columns = [f.name for f in fields(TABLES[table])]
    definitions = [f"{name} PRIMARY KEY" if name == KEYS[table] else name for name in columns]
    connection.execute(f"DROP TABLE IF EXISTS {table}")
    connection.execute(f"CREATE TABLE {table} ({', '.join(definitions)})")
    marks = ", ".join("?" * len(columns))
    connection.executemany(f"INSERT INTO {table} VALUES ({marks})", (astuple(r) for r in rows))


def save(dataset: Dataset, analytics_db: Path, labels_db: Path) -> None:
    analytics_db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(analytics_db)) as db, db:
        _create(db, "customers", dataset.customers)
        _create(db, "merchants", dataset.merchants)
        _create(db, "transactions", dataset.transactions)
        db.execute("CREATE INDEX by_customer ON transactions (customer_id, occurred_at)")
    with closing(sqlite3.connect(labels_db)) as db, db:
        db.execute("DROP TABLE IF EXISTS labels")
        db.execute("CREATE TABLE labels (transaction_id PRIMARY KEY, pattern)")
        db.executemany("INSERT INTO labels VALUES (?, ?)", dataset.fraud.items())


class Repository:
    """Queries on the analytics database; only `record` opens it for writing."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)

    def _fetch(self, sql: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        with closing(self._connect()) as db:
            return db.execute(sql, params).fetchall()

    def customer(self, customer_id: str) -> Customer | None:
        rows = self._fetch("SELECT * FROM customers WHERE customer_id = ?", (customer_id,))
        return Customer(*rows[0]) if rows else None

    def merchant(self, merchant_id: str) -> Merchant | None:
        rows = self._fetch("SELECT * FROM merchants WHERE merchant_id = ?", (merchant_id,))
        return Merchant(*rows[0]) if rows else None

    def transaction(self, transaction_id: str) -> Transaction | None:
        rows = self._fetch(
            "SELECT * FROM transactions WHERE transaction_id = ?", (transaction_id,)
        )
        return Transaction(*rows[0]) if rows else None

    def history(self, customer_id: str, before: str) -> list[Transaction]:
        """Transactions strictly before `before`, oldest first (point in time)."""
        rows = self._fetch(
            "SELECT * FROM transactions WHERE customer_id = ? AND occurred_at < ? "
            "ORDER BY occurred_at, transaction_id",
            (customer_id, before),
        )
        return [Transaction(*row) for row in rows]

    def everything(self) -> tuple[list[Customer], list[Merchant], list[Transaction]]:
        """All rows, transactions in chronological order (batch scoring)."""
        return (
            [Customer(*r) for r in self._fetch("SELECT * FROM customers", ())],
            [Merchant(*r) for r in self._fetch("SELECT * FROM merchants", ())],
            [
                Transaction(*r)
                for r in self._fetch(
                    "SELECT * FROM transactions ORDER BY occurred_at, transaction_id", ()
                )
            ],
        )

    def record(self, transaction: Transaction) -> bool:
        """Append a newly scored transaction so that later ones see it. False if already known."""
        marks = ", ".join("?" * len(fields(Transaction)))
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            cursor = db.execute(
                f"INSERT OR IGNORE INTO transactions VALUES ({marks})", astuple(transaction)
            )
            return cursor.rowcount == 1

    def ready(self) -> bool:
        try:
            self._fetch("SELECT 1 FROM transactions LIMIT 1", ())
        except sqlite3.Error:
            return False
        return True
