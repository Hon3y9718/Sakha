"""The tool fingerprints the user confirmed for each connector, in the local SQLite file."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path

from agentos.core.audit import Actor, AuditError, AuditEvent, AuditLog, Outcome
from agentos.core.connectors import check_connector_name
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Clock
from agentos.store.database import open_private_database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fingerprints (
    connector TEXT NOT NULL,
    tool TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    confirmed_at INTEGER NOT NULL,
    PRIMARY KEY (connector, tool)
);
"""


class ConnectorStoreError(Exception):
    """The fingerprints could not be read or changed, or the change could not be audited."""


class SqliteConnectorStore:
    """Confirmed tool fingerprints; only this class writes them, and only on the user's say.

    Every confirm and every forget is audited before it is made, so a change that cannot be
    audited is not made. Audit records are never deleted.
    """

    def __init__(self, path: Path, clock: Clock, user: UserId, audit: AuditLog) -> None:
        self._clock = clock
        self._user = user
        self._audit = audit
        with _guard(f"cannot open the connector store {str(path)!r}"):
            self._db = open_private_database(path, _SCHEMA)

    def confirmed(self, connector: str) -> dict[str, str]:
        """Tool name to confirmed fingerprint for one connector, as `review` takes it."""
        check_connector_name(connector)
        with _guard("cannot read the confirmed tools"):
            rows = self._db.execute(
                "SELECT tool, fingerprint FROM fingerprints WHERE connector = ?", (connector,)
            ).fetchall()
        return dict(rows)

    def confirm(self, connector: str, tool: str, fingerprint: str) -> None:
        """Stores the fingerprint of a tool the user confirmed, replacing an older one."""
        check_connector_name(connector)
        with _guard("cannot confirm the tool"):
            old = self.confirmed(connector).get(tool)
        self._change(
            "connector_tool_confirmed",
            {
                "connector": connector,
                "tool": escape_for_display(tool),
                "old": None if old is None else escape_for_display(old),
                "new": escape_for_display(fingerprint),
            },
            "INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)",
            (connector, tool, fingerprint, self._clock.now().millis),
        )

    def forget(self, connector: str) -> None:
        """Deletes the fingerprints of one connector (when it is removed)."""
        check_connector_name(connector)
        old = self.confirmed(connector)
        self._change(
            "connector_forgotten",
            {
                "connector": connector,
                "tools": {escape_for_display(t): escape_for_display(f) for t, f in old.items()},
            },
            "DELETE FROM fingerprints WHERE connector = ?",
            (connector,),
        )

    def close(self) -> None:
        """Closes the file."""
        self._db.close()

    def _change(
        self, kind: str, detail: JsonObject, sql: str, values: tuple[str | int, ...]
    ) -> None:
        """Audits the change first, so a change that cannot be audited is not made."""
        with _guard("cannot audit the change"):
            self._append(kind, "ok", detail)
        try:
            with self._db:
                self._db.execute(sql, values)
        except sqlite3.Error as error:
            with suppress(AuditError):
                self._append(kind, "error", detail)
            raise ConnectorStoreError(f"cannot change the confirmed tools: {error}") from None

    def _append(self, kind: str, outcome: Outcome, detail: JsonObject) -> None:
        self._audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=self._clock.now(),
                user=self._user,
                task=None,
                actor=Actor("user", "connectors"),
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )


@contextmanager
def _guard(what: str) -> Generator[None]:
    try:
        yield
    except (OSError, sqlite3.Error, AuditError) as error:
        raise ConnectorStoreError(f"{what}: {error}") from None
