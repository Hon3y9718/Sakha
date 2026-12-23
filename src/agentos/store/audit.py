"""The audit log in a local SQLite file. Events can be added but never changed or deleted."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import cast
from uuid import UUID

from agentos.core.audit import Actor, AuditError, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.database import open_private_database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    at INTEGER NOT NULL,
    user TEXT NOT NULL,
    task TEXT,
    actor_kind TEXT NOT NULL,
    actor_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_events_task ON audit_events (task, seq);
CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events cannot be deleted'); END;
"""


class SqliteAuditLog:
    """An `AuditLog` stored in one SQLite file, created readable only by its owner."""

    def __init__(self, path: Path, redactor: Redactor) -> None:
        self._redactor = redactor
        try:
            self._db = open_private_database(path, _SCHEMA)
        except (OSError, sqlite3.Error) as error:
            raise AuditError(f"cannot open the audit log {str(path)!r}: {error}") from None

    def append(self, event: AuditEvent) -> None:
        """Stores the event with secrets removed, or raises `AuditError` and stores nothing."""
        redact = self._redactor
        row = (
            str(event.id),
            event.at.millis,
            event.user.value,
            str(event.task) if event.task else None,
            event.actor.kind,
            redact.redact(event.actor.name),
            event.kind,
            event.outcome,
            json.dumps(redact.redact_json(event.detail)),  # ASCII only: odd characters stay escaped
        )
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO audit_events VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row
                )
        except sqlite3.Error as error:
            raise AuditError(f"cannot write the audit event: {error}") from None

    def for_task(self, task: TaskId) -> list[AuditEvent]:
        """That task's events, in the order they were appended."""
        return self._events("task = ?", (str(task),), task)

    def without_task(self) -> list[AuditEvent]:
        """The events that belong to no task (a setting changed in the chat), in order."""
        return self._events("task IS NULL", (), None)

    def _events(self, where: str, values: tuple[str, ...], task: TaskId | None) -> list[AuditEvent]:
        rows = self._db.execute(
            "SELECT id, at, user, actor_kind, actor_name, kind, outcome, detail "
            f"FROM audit_events WHERE {where} ORDER BY seq",
            values,
        )
        return [
            AuditEvent(
                id=UUID(event_id),
                at=Timestamp(at),
                user=UserId(user),
                task=task,
                actor=Actor(actor_kind, actor_name),
                kind=kind,
                outcome=outcome,
                detail=cast("JsonObject", json.loads(detail)),
            )
            for event_id, at, user, actor_kind, actor_name, kind, outcome, detail in rows
        ]

    def close(self) -> None:
        """Closes the file. Appending afterwards raises `AuditError`."""
        self._db.close()
