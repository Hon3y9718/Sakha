"""Task records in the same local SQLite file as the audit log."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import UUID

from agentos.core.derived import DerivedSource, expires_at, is_expired
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId, UserId
from agentos.core.secrets import Redactor
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Origin,
    Running,
    Sender,
    Succeeded,
    Task,
    TaskStatus,
    TaskStoreError,
    UserCommand,
)
from agentos.core.time import Clock, SystemClock, Timestamp
from agentos.store.database import open_private_database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    user TEXT NOT NULL,
    origin TEXT NOT NULL,
    input TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome TEXT,
    created_at INTEGER NOT NULL,
    finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS tasks_by_user ON tasks (user, created_at, seq);
"""
# Added after the first release: who sent the task through the API, and what the user refused.
# Older files get them on open.
_SENDER_COLUMNS = {
    "sender_name": "TEXT",
    "sender_kind": "TEXT",
    "sender_device": "INTEGER",
    "denied": "TEXT",
}
# Added for data derived from Google: its source tag and the absolute time it must be gone.
_DERIVED_COLUMNS = {"derived_source": "TEXT", "derived_expires_at": "INTEGER"}
_SELECT = (
    "SELECT id, origin, sender_name, sender_kind, sender_device, input, status, outcome, "
    "created_at, finished_at, denied, derived_expires_at FROM tasks"
)
EXPIRED_NOTE = "(this result came from Google data and expired after 30 days)"


class SqliteTaskStore:
    """A `TaskStore` in one SQLite file, created readable only by its owner."""

    def __init__(self, path: Path, redactor: Redactor, clock: Clock | None = None) -> None:
        self._redactor = redactor
        self._clock = clock or SystemClock()
        try:
            self._db = open_private_database(path, _SCHEMA)
            self._db.execute(
                "PRAGMA secure_delete = ON"
            )  # a swept text leaves no trace in the file
            self._add_columns()
        except (OSError, sqlite3.Error) as error:
            raise TaskStoreError(f"cannot open the task store {str(path)!r}: {error}") from None

    def insert(self, task: Task) -> None:
        """Stores a new, unfinished task with secrets removed, or raises `TaskStoreError`."""
        if not isinstance(task.status, Running):
            raise TaskStoreError("only a new task can be inserted; use finish for its outcome")
        sender = task.origin.sender if isinstance(task.origin, UserCommand) else None
        row = (
            str(task.id),
            task.user.value,
            _encode_origin(task.origin),
            sender.name if sender else None,
            sender.kind.value if sender else None,
            sender.device_id if sender else None,
            self._redactor.redact(task.input),
            task.created_at.millis,
        )
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO tasks "
                    "(id, user, origin, sender_name, sender_kind, sender_device, input, status, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?)",
                    row,
                )
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot store the task: {error}") from None

    def finish(self, task: Task) -> None:
        """Records a finished task's outcome once, or raises `TaskStoreError`."""
        status, finished_at = task.status, task.finished_at
        if isinstance(status, Running) or finished_at is None:
            raise TaskStoreError("the task is not finished")
        kind, outcome = self._encode(status)
        refused = status.denied if isinstance(status, Succeeded) else None
        denied = None if refused is None else self._redactor.redact(refused)
        try:
            with self._db:
                changed = self._db.execute(
                    "UPDATE tasks SET status = ?, outcome = ?, finished_at = ?, denied = ? "
                    "WHERE id = ? AND finished_at IS NULL",
                    (kind, outcome, finished_at.millis, denied, str(task.id)),
                ).rowcount
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot record the outcome: {error}") from None
        if changed != 1:
            raise TaskStoreError("the task was never stored or already has an outcome")

    def mark_derived(self, task: TaskId, source: DerivedSource) -> None:
        """Tags a finished task's outcome as derived from `source`, expiring 30 days from now.

        A task is marked once; a second mark cannot extend the time. Raises `TaskStoreError`.
        """
        expiry = expires_at(self._clock.now())
        try:
            with self._db:
                changed = self._db.execute(
                    "UPDATE tasks SET derived_source = ?, derived_expires_at = ? "
                    "WHERE id = ? AND finished_at IS NOT NULL AND derived_source IS NULL",
                    (source.value, expiry.millis, str(task)),
                ).rowcount
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot tag the outcome: {error}") from None
        if changed != 1:
            raise TaskStoreError("the task is unknown, not finished or already tagged")

    def sweep(self, now: Timestamp) -> int:
        """Deletes the outcome text of every derived task expired at `now`; gives how many."""
        try:
            with self._db:
                return self._db.execute(
                    "UPDATE tasks SET outcome = NULL, denied = NULL "
                    "WHERE derived_expires_at <= ? AND outcome IS NOT NULL",
                    (now.millis,),
                ).rowcount
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot sweep the expired outcomes: {error}") from None

    def fail_running_api_tasks(self, now: Timestamp, reason: str) -> list[TaskId]:
        """Ends every API task still running as failed (a server crash left it); gives their ids."""
        try:
            with self._db:
                rows = self._db.execute(
                    "SELECT id FROM tasks WHERE status = 'running' AND origin = ?",
                    (Channel.API.value,),
                ).fetchall()
                self._db.execute(
                    "UPDATE tasks SET status = 'failed', outcome = ?, finished_at = ? "
                    "WHERE status = 'running' AND origin = ?",
                    (self._redactor.redact(reason), now.millis, Channel.API.value),
                )
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot close the unfinished tasks: {error}") from None
        return [TaskId.parse(row[0]) for row in rows]

    def recent(self, user: UserId, limit: int) -> list[Task]:
        """That user's tasks, newest first, at most `limit`; none for a limit of 0 or less."""
        return self._read(
            " WHERE user = ? ORDER BY created_at DESC, seq DESC LIMIT ?",
            (user.value, max(limit, 0)),
            user,
        )

    def get(self, user: UserId, task: TaskId) -> Task | None:
        """That user's task with this id, or `None`."""
        found = self._read(" WHERE user = ? AND id = ?", (user.value, str(task)), user)
        return found[0] if found else None

    def outcomes_since(self, since: Timestamp) -> dict[str, int]:
        """How many tasks (of any user) ended since `since`, by outcome."""
        try:
            rows = self._db.execute(
                "SELECT status, COUNT(*) FROM tasks WHERE finished_at >= ? GROUP BY status",
                (since.millis,),
            ).fetchall()
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot read the tasks: {error}") from None
        return {status: count for status, count in rows}

    def running_count(self) -> int:
        """How many tasks (of any user) have no outcome yet."""
        try:
            (count,) = self._db.execute(
                "SELECT COUNT(*) FROM tasks WHERE status = 'running'"
            ).fetchone()
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot read the tasks: {error}") from None
        return int(count)

    def writable(self) -> bool:
        """Whether the file can take a write right now (takes the write lock, writes nothing)."""
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("ROLLBACK")
        except sqlite3.Error:
            return False
        return True

    def _read(self, clause: str, values: tuple[str | int, ...], user: UserId) -> list[Task]:
        try:
            rows = self._db.execute(_SELECT + clause, values).fetchall()
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot read the tasks: {error}") from None
        now = self._clock.now()
        return [
            Task(
                id=TaskId.parse(task_id),
                user=user,
                origin=_decode_origin(
                    origin,
                    None
                    if sender_name is None
                    else Sender(sender_name, DeviceKind(sender_kind), sender_device),
                ),
                input=text,
                status=_decode_status(
                    status,
                    EXPIRED_NOTE
                    if expiry is not None and is_expired(Timestamp(expiry), now)
                    else outcome,
                    None if expiry is not None and is_expired(Timestamp(expiry), now) else denied,
                ),
                created_at=Timestamp(created_at),
                finished_at=Timestamp(finished_at) if finished_at is not None else None,
            )
            for (
                task_id,
                origin,
                sender_name,
                sender_kind,
                sender_device,
                text,
                status,
                outcome,
                created_at,
                finished_at,
                denied,
                expiry,
            ) in rows
        ]

    def _add_columns(self) -> None:
        have = {row[1] for row in self._db.execute("PRAGMA table_info(tasks)")}
        with self._db:
            for column, sql_type in {**_SENDER_COLUMNS, **_DERIVED_COLUMNS}.items():
                if column not in have:
                    self._db.execute(f"ALTER TABLE tasks ADD COLUMN {column} {sql_type}")

    def close(self) -> None:
        """Closes the file. Using the store afterwards raises `TaskStoreError`."""
        self._db.close()

    def _encode(self, status: Succeeded | Failed | Cancelled) -> tuple[str, str | None]:
        match status:
            case Succeeded(reply):
                return "succeeded", self._redactor.redact(reply)
            case Failed(reason):
                return "failed", self._redactor.redact(reason)
            case Cancelled():
                return "cancelled", None


def _decode_status(kind: str, outcome: str | None, denied: str | None) -> TaskStatus:
    match kind:
        case "running":
            return Running()
        case "succeeded":
            return Succeeded(outcome or "", denied)
        case "failed":
            return Failed(outcome or "")
        case "cancelled":
            return Cancelled()
        case _:
            raise TaskStoreError(f"the task file has an unknown status {kind!r}")


def _encode_origin(origin: Origin) -> str:
    match origin:
        case UserCommand(channel):
            return channel.value
        case FromOrder(order_id, name):
            return f"order:{order_id}:{name}"


def _decode_origin(text: str, sender: Sender | None) -> Origin:
    if text.startswith("order:"):
        try:
            _, order_id, name = text.split(":", 2)
            return FromOrder(UUID(order_id), name)
        except ValueError:
            raise TaskStoreError("the task file has an unreadable order origin") from None
    try:
        return UserCommand(Channel(text), sender)
    except ValueError:
        raise TaskStoreError(f"the task file has an unknown origin {text!r}") from None
