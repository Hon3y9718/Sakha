"""Catches the log records an agent run writes, stamped the way the real handler would see them."""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from agentos.core.logctx import ContextFilter


class LogCapture(logging.Handler):
    """Keeps every record it is given, after the context filter has stamped it."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []
        self.addFilter(ContextFilter())

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def events(self) -> list[logging.LogRecord]:
        """Only the records made with `log_event`."""
        return [record for record in self.records if hasattr(record, "event")]

    def named(self, event: str) -> list[logging.LogRecord]:
        return [record for record in self.events() if getattr(record, "event") == event]  # noqa: B009


@contextmanager
def capturing(name: str = "agentos") -> Generator[LogCapture]:
    """Attaches a capture to the logger for the length of the block."""
    logger = logging.getLogger(name)
    handler = LogCapture()
    before = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before)


def data(record: logging.LogRecord) -> dict[str, object]:
    """The fields of a record made with `log_event`."""
    return dict(getattr(record, "data"))  # noqa: B009
