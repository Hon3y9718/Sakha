"""Where the log goes: the level the user asked for, and keeping the table from growing forever."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from agentos.cli.errors import StartupError
from agentos.core.logctx import ContextFilter
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.logs import LogStoreError, SqliteLogHandler

KEEP_DAYS = 30
KEEP_ROWS = 200_000
LEVEL_VARIABLE = "AGENTOS_LOG"
_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}


LEVEL_NAMES = tuple(_LEVELS)


def log_level(environ: Mapping[str, str]) -> int:
    """The level from `AGENTOS_LOG` (default INFO). Raises `StartupError` naming the variable."""
    text = environ.get(LEVEL_VARIABLE, "").strip().lower()
    if not text:
        return logging.INFO
    if text not in _LEVELS:
        raise StartupError(f"{LEVEL_VARIABLE} must be one of {', '.join(_LEVELS)}.")
    return _LEVELS[text]


class LogTable:
    """The log table, attached to the `agentos` loggers for as long as the app runs."""

    def __init__(self, handler: SqliteLogHandler, previous_level: int) -> None:
        self.handler = handler
        self._previous_level = previous_level

    def close(self) -> None:
        """Takes the handler off and gives the logger its old level back."""
        logger = logging.getLogger("agentos")
        logger.removeHandler(self.handler)
        logger.setLevel(self._previous_level)
        self.handler.close()


def open_logs(
    path: Path,
    redactor: Redactor,
    level: int,
    now: Timestamp,
    *,
    keep_days: int = KEEP_DAYS,
    keep_rows: int = KEEP_ROWS,
) -> tuple[LogTable | None, str | None]:
    """Starts keeping the log; gives a notice instead if the table cannot be used."""
    try:
        handler = SqliteLogHandler(path, redactor)
    except LogStoreError as error:
        return None, f"The log could not be opened, so this session is not logged ({error})"
    try:
        handler.trim(now, keep_days, keep_rows)
    except LogStoreError as error:
        handler.close()
        return None, f"The log could not be used, so this session is not logged ({error})"
    handler.addFilter(ContextFilter())
    logger = logging.getLogger("agentos")
    table = LogTable(handler, logger.level)
    logger.setLevel(level)
    logger.addHandler(handler)
    return table, None
