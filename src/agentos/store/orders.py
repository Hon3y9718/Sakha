"""Standing orders and their run state in the same local SQLite file as the audit log."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import UUID

from agentos.core.ids import UserId
from agentos.core.orders import OrderState, OrderStoreError, RunOutcome, StandingOrder
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.database import open_private_database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    user TEXT NOT NULL,
    name TEXT NOT NULL,
    text TEXT NOT NULL,
    schedule TEXT NOT NULL,
    zone TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    last_scheduled INTEGER,
    last_outcome TEXT,
    failures INTEGER NOT NULL DEFAULT 0,
    resumed_at INTEGER,
    UNIQUE (user, name)
);
CREATE TABLE IF NOT EXISTS order_runs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    user TEXT NOT NULL,
    scheduled_at INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS order_runs_by_user ON order_runs (user, at);
"""

_COLUMNS = "id, user, name, text, schedule, zone, enabled, created_at"


class SqliteOrderStore:
    """An `OrderStore` in one SQLite file, created readable only by its owner."""

    def __init__(self, path: Path, redactor: Redactor) -> None:
        self._redactor = redactor
        try:
            self._db = open_private_database(path, _SCHEMA)
        except (OSError, sqlite3.Error) as error:
            raise OrderStoreError(f"cannot open the order store {str(path)!r}: {error}") from None

    def add(self, order: StandingOrder) -> None:
        """Stores a new order with secrets removed from its text, or raises `OrderStoreError`."""
        self._write(
            f"INSERT INTO orders ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(order.id),
                order.user.value,
                order.name,
                self._redactor.redact(order.text),
                order.schedule,
                order.zone,
                int(order.enabled),
                order.created_at.millis,
            ),
        )

    def list(self, user: UserId) -> list[StandingOrder]:
        """That user's orders, oldest first."""
        return self._read(
            f"SELECT {_COLUMNS} FROM orders WHERE user = ? ORDER BY seq", (user.value,)
        )

    def find(self, user: UserId, name: str) -> StandingOrder | None:
        """That user's order called `name`, if there is one."""
        found = self._read(
            f"SELECT {_COLUMNS} FROM orders WHERE user = ? AND name = ?", (user.value, name)
        )
        return found[0] if found else None

    def set_enabled(
        self, user: UserId, name: str, enabled: bool, at: Timestamp | None = None
    ) -> None:
        """Pauses or resumes an order; resuming clears its failures in a row and keeps `at`."""
        self._write_one(
            "UPDATE orders SET enabled = ?, "
            "failures = CASE WHEN ? THEN 0 ELSE failures END, "
            "resumed_at = CASE WHEN ? THEN ? ELSE resumed_at END "
            "WHERE user = ? AND name = ?",
            (
                int(enabled),
                int(enabled),
                int(enabled),
                at.millis if at is not None else None,
                user.value,
                name,
            ),
        )

    def delete(self, user: UserId, name: str) -> None:
        """Removes an order from the schedule. Tasks and audit records are other tables."""
        self._write_one("DELETE FROM orders WHERE user = ? AND name = ?", (user.value, name))

    def state(self, order_id: UUID) -> OrderState:
        """The order's run state, or raises `OrderStoreError` for an unknown order."""
        try:
            row = self._db.execute(
                "SELECT last_scheduled, last_outcome, failures, resumed_at FROM orders "
                "WHERE id = ?",
                (str(order_id),),
            ).fetchone()
        except sqlite3.Error as error:
            raise OrderStoreError(f"cannot read the order: {error}") from None
        if row is None:
            raise OrderStoreError("there is no such order")
        scheduled, outcome, failures, resumed = row
        try:
            last = RunOutcome(outcome) if outcome is not None else None
        except ValueError:
            raise OrderStoreError(f"the order file has an unknown outcome {outcome!r}") from None
        return OrderState(
            Timestamp(scheduled) if scheduled is not None else None,
            last,
            failures,
            Timestamp(resumed) if resumed is not None else None,
        )

    def record_run(
        self, order_id: UUID, scheduled: Timestamp, outcome: RunOutcome, tokens: int, at: Timestamp
    ) -> None:
        """Records a handled scheduled time, its outcome and the tokens the run used."""
        try:
            with self._db:
                row = self._db.execute(
                    "SELECT user, failures FROM orders WHERE id = ?", (str(order_id),)
                ).fetchone()
                if row is None:
                    raise OrderStoreError("there is no such order")
                user, failures = row
                if outcome is RunOutcome.FAILED:
                    failures += 1
                elif outcome is RunOutcome.SUCCEEDED:
                    failures = 0
                self._db.execute(
                    "UPDATE orders SET last_scheduled = ?, last_outcome = ?, failures = ? "
                    "WHERE id = ?",
                    (scheduled.millis, outcome.value, failures, str(order_id)),
                )
                self._db.execute(
                    "INSERT INTO order_runs (order_id, user, scheduled_at, outcome, tokens, at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (str(order_id), user, scheduled.millis, outcome.value, tokens, at.millis),
                )
        except sqlite3.Error as error:
            raise OrderStoreError(f"cannot record the run: {error}") from None

    def tokens_since(self, user: UserId, since: Timestamp) -> int:
        """Tokens used by that user's order runs recorded at or after `since`."""
        try:
            (total,) = self._db.execute(
                "SELECT COALESCE(SUM(tokens), 0) FROM order_runs WHERE user = ? AND at >= ?",
                (user.value, since.millis),
            ).fetchone()
        except sqlite3.Error as error:
            raise OrderStoreError(f"cannot read the runs: {error}") from None
        return total

    def close(self) -> None:
        """Closes the file. Using the store afterwards raises `OrderStoreError`."""
        self._db.close()

    def _read(self, sql: str, values: tuple[str, ...]) -> list[StandingOrder]:
        try:
            rows = self._db.execute(sql, values).fetchall()
        except sqlite3.Error as error:
            raise OrderStoreError(f"cannot read the orders: {error}") from None
        return [
            StandingOrder(
                id=UUID(order_id),
                user=UserId(user),
                name=name,
                text=text,
                schedule=schedule,
                zone=zone,
                enabled=bool(enabled),
                created_at=Timestamp(created_at),
            )
            for order_id, user, name, text, schedule, zone, enabled, created_at in rows
        ]

    def _write(self, sql: str, values: tuple[str | int | None, ...]) -> int:
        try:
            with self._db:
                return self._db.execute(sql, values).rowcount
        except sqlite3.Error as error:
            raise OrderStoreError(f"cannot change the orders: {error}") from None

    def _write_one(self, sql: str, values: tuple[str | int | None, ...]) -> None:
        if self._write(sql, values) != 1:
            raise OrderStoreError("there is no such order")
