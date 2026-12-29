"""SQL access for the agent, safe by construction.

Each investigation gets its own in-memory database holding only what that case needs: the
alerted customer's transactions up to the alert, and the merchants they touched. On top of
that, a SQLite authorizer allows nothing but SELECT on those tables.
"""

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from copilote.agent.injection import sanitize
from copilote.data.store import Repository
from copilote.domain import Transaction

MAX_ROWS = 50
MAX_STEPS = 200_000  # SQLite virtual machine instructions, to stop runaway joins
ALLOWED_TABLES = {"transactions", "customer", "merchants"}
ALLOWED_FUNCTIONS = {
    "abs", "avg", "coalesce", "count", "date", "datetime", "ifnull", "julianday", "length",
    "like", "lower", "max", "min", "round", "strftime", "substr", "sum", "time", "total", "upper",
}  # fmt: skip

SCHEMA = """\
transactions(transaction_id, occurred_at, amount, channel, device_id, country, merchant_id, memo)
customer(customer_id, home_city, home_country, account_opened)
merchants(merchant_id, name, category, city, country)"""


class QueryRejected(Exception):
    """The query is not allowed or failed; the message is safe to return to the model."""


def _authorize(action: int, arg1: Any, arg2: Any, _db: Any, _source: Any) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and arg1 in ALLOWED_TABLES:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() in ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


@dataclass
class Sandbox:
    connection: sqlite3.Connection
    # Set when any string copied into the sandbox looked like a prompt injection.
    suspicious: list[str] = field(default_factory=list)

    def query(self, sql: str) -> dict[str, Any]:
        steps = {"count": 0}

        def watchdog() -> int:
            steps["count"] += 1000
            return int(steps["count"] > MAX_STEPS)

        self.connection.set_progress_handler(watchdog, 1000)
        try:
            cursor = self.connection.execute(sql)
            if cursor.description is None:
                raise QueryRejected("Seules les requêtes SELECT sont permises.")
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except (sqlite3.Error, sqlite3.Warning) as error:
            raise QueryRejected(f"Requête refusée : {error}") from error
        finally:
            self.connection.set_progress_handler(None, 0)
        return {
            "columns": [column[0] for column in cursor.description],
            # Sanitized again on the way out: SQL can rebuild a string the input filter hid.
            "rows": [
                [sanitize(v)[0] if isinstance(v, str) else v for v in r] for r in rows[:MAX_ROWS]
            ],
            "truncated": len(rows) > MAX_ROWS,
        }


def build_sandbox(repository: Repository, alert: Transaction) -> Sandbox:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    sandbox = Sandbox(connection)

    def clean(value: str, origin: str) -> str:
        text, flagged = sanitize(value)
        if flagged:
            sandbox.suspicious.append(origin)
        return text

    connection.executescript(
        "CREATE TABLE transactions(transaction_id, occurred_at, amount, channel, device_id,"
        " country, merchant_id, memo);"
        "CREATE TABLE customer(customer_id, home_city, home_country, account_opened);"
        "CREATE TABLE merchants(merchant_id, name, category, city, country);"
    )
    customer = repository.customer(alert.customer_id)
    if customer is None:
        raise ValueError(f"unknown customer {alert.customer_id}")
    connection.execute(
        "INSERT INTO customer VALUES (?, ?, ?, ?)",
        (customer.customer_id, customer.home_city, customer.home_country, customer.account_opened),
    )
    history = [*repository.history(alert.customer_id, alert.occurred_at), alert]
    for tx in history:
        connection.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                tx.transaction_id, tx.occurred_at, tx.amount, tx.channel,
                clean(tx.device_id, tx.transaction_id), tx.country, tx.merchant_id,
                clean(tx.memo, tx.transaction_id),
            ),
        )  # fmt: skip
    for merchant_id in sorted({tx.merchant_id for tx in history}):
        merchant = repository.merchant(merchant_id)
        if merchant:
            connection.execute(
                "INSERT INTO merchants VALUES (?, ?, ?, ?, ?)",
                (
                    merchant.merchant_id, clean(merchant.name, merchant.merchant_id),
                    merchant.category, merchant.city, merchant.country,
                ),
            )  # fmt: skip
    connection.commit()
    connection.set_authorizer(_authorize)
    return sandbox
