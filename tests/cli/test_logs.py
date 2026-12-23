"""Acceptance tests for the log level setting (docs/PLAN.md, LOG 7)."""

import logging
import time
from pathlib import Path

import pytest

from agentos.cli.logs import KEEP_DAYS, KEEP_ROWS, log_level, open_logs
from agentos.cli.runtime import StartupError
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.logs import SqliteLogHandler


def test_log_7_the_level_is_info_unless_the_environment_says_otherwise() -> None:
    assert log_level({}) == logging.INFO
    assert log_level({"AGENTOS_LOG": ""}) == logging.INFO
    assert log_level({"OTHER": "debug"}) == logging.INFO


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("debug", logging.DEBUG),
        ("INFO", logging.INFO),
        ("Warning", logging.WARNING),
        (" error ", logging.ERROR),
        ("critical", logging.CRITICAL),
    ],
)
def test_log_7_each_level_name_is_understood_in_any_case(text: str, level: int) -> None:
    assert log_level({"AGENTOS_LOG": text}) == level


@pytest.mark.parametrize(
    "text", ["loud", "10", "verbose", "info,debug", "sk-secret-value-0123456789"]
)
def test_log_7_anything_else_is_an_error_that_names_the_variable_and_not_the_value(
    text: str,
) -> None:
    with pytest.raises(StartupError) as caught:
        log_level({"AGENTOS_LOG": text})
    assert "AGENTOS_LOG" in str(caught.value)
    assert text not in str(caught.value)
    for name in ("debug", "info", "warning", "error", "critical"):
        assert name in str(caught.value)


def test_log_5_logs_are_kept_for_thirty_days_and_two_hundred_thousand_rows() -> None:
    assert (KEEP_DAYS, KEEP_ROWS) == (30, 200_000)


def test_log_5_starting_to_log_deletes_all_but_the_newest_rows(tmp_path: Path) -> None:
    path = tmp_path / "db"
    handler = SqliteLogHandler(path, Redactor([]))
    for number in range(6):
        record = logging.getLogger("x").makeRecord("x", logging.INFO, "", 0, f"m{number}", (), None)
        handler.handle(record)
    handler.close()
    table, notice = open_logs(
        path, Redactor([]), logging.INFO, Timestamp(int(time.time() * 1000)), keep_rows=3
    )
    assert notice is None
    assert table is not None
    try:
        assert [r.message for r in table.handler.recent(None, None, 10)] == ["m3", "m4", "m5"]
    finally:
        table.close()
