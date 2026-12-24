"""Task records in the same local SQLite file as the audit log."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import UUID

from agentos.core.ids import TaskId, UserId
from agentos.core.secrets import Redactor
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Origin,
    Running,
    Succeeded,
    Task,
    TaskStatus,
    TaskStoreError,
    UserCommand,
)
from agentos.core.time import Timestamp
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


class SqliteTaskStore:
    """A `TaskStore` in one SQLite file, created readable only by its owner."""

    def __init__(self, path: Path, redactor: Redactor) -> None:
        self._redactor = redactor
        try:
            self._db = open_private_database(path, _SCHEMA)
        except (OSError, sqlite3.Error) as error:
            raise TaskStoreError(f"cannot open the task store {str(path)!r}: {error}") from None

    def insert(self, task: Task) -> None:
        """Stores a new, unfinished task with secrets removed, or raises `TaskStoreError`."""
        if not isinstance(task.status, Running):
            raise TaskStoreError("only a new task can be inserted; use finish for its outcome")
        row = (
            str(task.id),
            task.user.value,
            _encode_origin(task.origin),
            self._redactor.redact(task.input),
            task.created_at.millis,
        )
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO tasks (id, user, origin, input, status, created_at) "
                    "VALUES (?, ?, ?, ?, 'running', ?)",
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
        try:
            with self._db:
                changed = self._db.execute(
                    "UPDATE tasks SET status = ?, outcome = ?, finished_at = ? "
                    "WHERE id = ? AND finished_at IS NULL",
                    (kind, outcome, finished_at.millis, str(task.id)),
                ).rowcount
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot record the outcome: {error}") from None
        if changed != 1:
            raise TaskStoreError("the task was never stored or already has an outcome")

    def recent(self, user: UserId, limit: int) -> list[Task]:
        """That user's tasks, newest first, at most `limit`; none for a limit of 0 or less."""
        try:
            rows = self._db.execute(
                "SELECT id, origin, input, status, outcome, created_at, finished_at "
                "FROM tasks WHERE user = ? ORDER BY created_at DESC, seq DESC LIMIT ?",
                (user.value, max(limit, 0)),
            ).fetchall()
        except sqlite3.Error as error:
            raise TaskStoreError(f"cannot read the tasks: {error}") from None
        return [
            Task(
                id=TaskId.parse(task_id),
                user=user,
                origin=_decode_origin(origin),
                input=text,
                status=_decode_status(status, outcome),
                created_at=Timestamp(created_at),
                finished_at=Timestamp(finished_at) if finished_at is not None else None,
            )
            for task_id, origin, text, status, outcome, created_at, finished_at in rows
        ]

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


def _decode_status(kind: str, outcome: str | None) -> TaskStatus:
    match kind:
        case "running":
            return Running()
        case "succeeded":
            return Succeeded(outcome or "")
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


def _decode_origin(text: str) -> Origin:
    if text.startswith("order:"):
        try:
            _, order_id, name = text.split(":", 2)
            return FromOrder(UUID(order_id), name)
        except ValueError:
            raise TaskStoreError("the task file has an unreadable order origin") from None
    try:
        return UserCommand(Channel(text))
    except ValueError:
        raise TaskStoreError(f"the task file has an unknown origin {text!r}") from None
