"""Log records in the local SQLite file, as rows that carry the task they belong to."""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import cast

from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.database import open_private_database

MAX_MESSAGE_CHARS = 500
MAX_FIELDS_CHARS = 8000
_LATEST = 2**62  # later than any time a record can have
BUSY_WAIT_MS = 250  # the longest a write waits for another writer before giving up
DAY_MS = 86_400_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS logs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    levelno INTEGER NOT NULL,
    level TEXT NOT NULL,
    logger TEXT NOT NULL,
    event TEXT NOT NULL,
    task TEXT,
    user TEXT,
    agent TEXT,
    step INTEGER,
    message TEXT NOT NULL,
    fields TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS logs_task ON logs (task, seq);
CREATE INDEX IF NOT EXISTS logs_at ON logs (at);
"""


class LogStoreError(Exception):
    """The log table could not be opened or read."""


@dataclass(frozen=True, slots=True)
class LogRow:
    """One stored record."""

    at: Timestamp
    level: str
    logger: str
    event: str
    task: str | None
    user: str | None
    agent: str | None
    step: int | None
    message: str
    fields: JsonObject


@dataclass(frozen=True, slots=True)
class ModelCalls:
    """Totals over the logged model calls of a period."""

    count: int
    tokens_in: int
    tokens_out: int
    latency_ms: int  # the sum over all calls


type _Stored = tuple[int, str, str, str, str | None, str | None, str | None, int | None, str, str]


class SqliteLogHandler(logging.Handler):
    """A logging handler that writes each record as a row, with secrets removed first.

    It never raises into the code that logged: a record it cannot redact, encode or store is
    dropped and counted, and the first storage failure is kept in `failure`.
    """

    def __init__(self, path: Path, redactor: Redactor) -> None:
        super().__init__()
        self._redactor = redactor
        self.dropped = 0
        self.failure: str | None = None
        try:
            self._db = open_private_database(path, _SCHEMA)
            self._db.execute(f"PRAGMA busy_timeout = {BUSY_WAIT_MS}")
        except (OSError, sqlite3.Error) as error:
            raise LogStoreError(f"cannot open the log table in {str(path)!r}: {error}") from None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            row = self._row(record)
        except Exception:  # noqa: BLE001 - a record that cannot be made safe is dropped, not raised
            self.dropped += 1
            return
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO logs VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row
                )
        except sqlite3.Error as error:
            self.dropped += 1
            if self.failure is None:
                self.failure = f"the log could not be written ({type(error).__name__})"

    def _row(self, record: logging.LogRecord) -> tuple[object, ...]:
        redact = self._redactor
        message = redact.redact(record.getMessage())[:MAX_MESSAGE_CHARS]
        raw: object = getattr(record, "data", None)
        fields: JsonObject = (
            cast("JsonObject", redact.redact_json(cast("JsonValue", raw)))
            if isinstance(raw, dict)
            else {}
        )
        if record.exc_info and record.exc_info[0] is not None:
            fields = {**fields, "exception": record.exc_info[0].__name__}
        encoded = json.dumps(fields)
        if len(encoded) > MAX_FIELDS_CHARS:
            encoded = json.dumps({"truncated": True})
        return (
            int(record.created * 1000),
            record.levelno,
            record.levelname,
            redact.redact(record.name),
            str(getattr(record, "event", "log")),
            getattr(record, "task_id", None),
            getattr(record, "user", None),
            getattr(record, "agent", None),
            getattr(record, "step", None),
            message,
            encoded,
        )

    def recent(
        self,
        task: TaskId | None,
        level: str | None,
        limit: int,
        *,
        offset: int = 0,
        since: Timestamp | None = None,
        until: Timestamp | None = None,
    ) -> list[LogRow]:
        """The newest `limit` rows after skipping the newest `offset` (of one task, of this level
        or worse, and from `since` to `until` inclusive), oldest first."""
        minimum = 0
        if level is not None:
            numbers = logging.getLevelNamesMapping()
            if level.upper() not in numbers:
                raise LogStoreError(f"{level!r} is not a log level")
            minimum = numbers[level.upper()]
        if limit <= 0:
            return []
        try:
            rows: list[_Stored] = self._db.execute(  # type: ignore[assignment]
                "SELECT at, level, logger, event, task, user, agent, step, message, fields FROM ("
                "SELECT * FROM logs WHERE (? IS NULL OR task = ?) AND levelno >= ? "
                "AND at >= ? AND at <= ? ORDER BY seq DESC LIMIT ? OFFSET ?) ORDER BY seq",
                (
                    str(task) if task else None,
                    str(task) if task else None,
                    minimum,
                    since.millis if since else 0,
                    until.millis if until else _LATEST,
                    limit,
                    max(offset, 0),
                ),
            ).fetchall()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return [
            LogRow(
                Timestamp(at),
                level_name,
                logger,
                event,
                task_id,
                user,
                agent,
                step,
                message,
                cast("JsonObject", json.loads(fields)),
            )
            for at, level_name, logger, event, task_id, user, agent, step, message, fields in rows
        ]

    def spend_since(self, since: Timestamp) -> Decimal:
        """The dollars spent on model calls logged since `since`; unknown costs add 0."""
        try:
            (total,) = self._db.execute(
                "SELECT SUM(json_extract(fields, '$.cost')) FROM logs "
                "WHERE event = 'model_call' AND at >= ?",
                (since.millis,),
            ).fetchone()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return Decimal(0) if total is None else Decimal(str(total))

    def tokens_since(self, since: Timestamp) -> int:
        """The input and output tokens of every model call logged since `since`, priced or not."""
        try:
            (total,) = self._db.execute(
                "SELECT COALESCE(SUM(COALESCE(json_extract(fields, '$.tokens_in'), 0) "
                "+ COALESCE(json_extract(fields, '$.tokens_out'), 0)), 0) "
                "FROM logs WHERE event = 'model_call' AND at >= ?",
                (since.millis,),
            ).fetchone()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return int(total)

    def unpriced_calls_since(self, since: Timestamp) -> int:
        """How many finished model calls since `since` have no cost (the model has no price)."""
        try:
            (count,) = self._db.execute(
                "SELECT COUNT(*) FROM logs WHERE event = 'model_call' AND at >= ? "
                "AND json_extract(fields, '$.result') = 'ok' "
                "AND json_extract(fields, '$.cost') IS NULL",
                (since.millis,),
            ).fetchone()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return int(count)

    def model_calls_since(self, since: Timestamp) -> ModelCalls:
        """The number, tokens and total latency of the model calls logged since `since`."""
        try:
            row = self._db.execute(
                "SELECT COUNT(*), "
                "COALESCE(SUM(json_extract(fields, '$.tokens_in')), 0), "
                "COALESCE(SUM(json_extract(fields, '$.tokens_out')), 0), "
                "COALESCE(SUM(json_extract(fields, '$.latency_ms')), 0) "
                "FROM logs WHERE event = 'model_call' AND at >= ?",
                (since.millis,),
            ).fetchone()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return ModelCalls(*(int(n) for n in row))

    def errors_since(self, since: Timestamp) -> int:
        """How many records of level ERROR or worse were logged since `since`."""
        try:
            (count,) = self._db.execute(
                "SELECT COUNT(*) FROM logs WHERE levelno >= ? AND at >= ?",
                (logging.ERROR, since.millis),
            ).fetchone()
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot read the log: {error}") from None
        return int(count)

    def trim(self, now: Timestamp, max_age_days: int, keep_newest: int) -> int:
        """Deletes rows older than the age and all but the newest `keep_newest`; gives the count."""
        try:
            with self._db:
                old = self._db.execute(
                    "DELETE FROM logs WHERE at < ?", (now.millis - max_age_days * DAY_MS,)
                ).rowcount
                extra = self._db.execute(
                    "DELETE FROM logs WHERE seq <= (SELECT MAX(seq) FROM logs) - ?", (keep_newest,)
                ).rowcount
        except sqlite3.Error as error:
            raise LogStoreError(f"cannot trim the log: {error}") from None
        return old + extra

    def close(self) -> None:
        """Closes the file. Later records are dropped."""
        self._db.close()
        super().close()
