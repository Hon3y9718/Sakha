"""Acceptance tests for the log table (docs/PLAN.md, LOG 4, 5, 8 and 9)."""

import logging
import sqlite3
import stat
import time
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Actor, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.logctx import ContextFilter, bind_step, bind_task, log_event, unbind
from agentos.core.secrets import Redactor, Secret
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.logs import (
    MAX_FIELDS_CHARS,
    MAX_MESSAGE_CHARS,
    LogRow,
    LogStoreError,
    SqliteLogHandler,
)
from agentos.store.tasks import SqliteTaskStore

SECRET = "sk-logs-0123456789abcdef"
LOGGER = logging.getLogger("agentos.test.logs")
NOW = 1_800_000_000_000


class Setup:
    """A log handler attached to a logger, on a real file."""

    def __init__(self, path: Path, redactor: Redactor, level: int = logging.DEBUG) -> None:
        self.path = path
        self.handler = SqliteLogHandler(path, redactor)
        self.handler.addFilter(ContextFilter())
        self.handler.setLevel(level)
        LOGGER.setLevel(logging.DEBUG)
        LOGGER.addHandler(self.handler)

    def close(self) -> None:
        LOGGER.removeHandler(self.handler)
        self.handler.close()

    def rows(self) -> list[LogRow]:
        return self.handler.recent(None, None, 1000)


@pytest.fixture
def logs(tmp_path: Path) -> Iterator[Setup]:
    setup = Setup(tmp_path / "agentos.db", Redactor([Secret(SECRET)]))
    yield setup
    setup.close()


# LOG 4: what is written


def test_log_4_a_record_becomes_one_row_with_its_event_fields_and_the_task_it_belongs_to(
    logs: Setup,
) -> None:
    task = TaskId.new()
    token = bind_task(task, UserId.local(), "research")
    before = int(time.time() * 1000)
    try:
        bind_step(2)
        log_event(LOGGER, "model_call", model="m", tokens_in=3, cost=None, nested={"a": [1]})
    finally:
        unbind(token)
    (row,) = logs.rows()
    assert before <= row.at.millis <= int(time.time() * 1000)
    assert (row.level, row.logger, row.event) == ("INFO", "agentos.test.logs", "model_call")
    assert (row.task, row.user, row.agent, row.step) == (str(task), "local", "research", 2)
    assert row.message == "model_call"
    assert row.fields == {"model": "m", "tokens_in": 3, "cost": None, "nested": {"a": [1]}}


def test_log_4_a_record_made_outside_a_task_has_no_task_fields(logs: Setup) -> None:
    log_event(LOGGER, "startup")
    (row,) = logs.rows()
    assert (row.task, row.user, row.agent, row.step) == (None, None, None, None)


def test_log_4_a_plain_warning_is_stored_as_a_log_event_with_its_message(logs: Setup) -> None:
    LOGGER.warning("the reporter failed: %s", "RuntimeError")
    (row,) = logs.rows()
    assert (row.level, row.event) == ("WARNING", "log")
    assert row.message == "the reporter failed: RuntimeError"
    assert row.fields == {}


def test_log_4_an_exception_stores_only_its_type_never_its_text_or_traceback(logs: Setup) -> None:
    try:
        raise ValueError("private details")
    except ValueError:
        LOGGER.exception("it broke")
    (row,) = logs.rows()
    assert row.fields == {"exception": "ValueError"}
    assert "private details" not in logs.path.read_bytes().decode("latin-1")


@pytest.mark.parametrize("place", ["message", "argument", "field", "nested", "key", "list"])
def test_log_4_a_secret_in_any_place_never_reaches_the_file(place: str, logs: Setup) -> None:
    other = "tok-other-98d7c6b5a4f30211"
    if place == "message":
        LOGGER.warning(f"key {SECRET} seen")
    elif place == "argument":
        LOGGER.warning("key %s seen", SECRET)
    elif place == "field":
        log_event(LOGGER, "x", note=f"a {SECRET} b")
    elif place == "nested":
        log_event(LOGGER, "x", deep={"a": {"b": f"{SECRET}"}})
    elif place == "key":
        log_event(LOGGER, "x", **{f"k{SECRET}": 1})
    else:
        log_event(LOGGER, "x", items=["fine", f"{SECRET}!"])
    raw = logs.path.read_bytes().decode("latin-1")
    assert SECRET not in raw
    assert other not in raw
    (row,) = logs.rows()
    assert "[REDACTED]" in repr(row)


@given(st.text(alphabet="abcdef0123456789", min_size=8, max_size=20))
def test_log_4_whatever_secret_is_registered_it_is_removed_from_every_place(tail: str) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        value = "K" + tail
        setup = Setup(Path(folder) / "db", Redactor([Secret(value)]))
        try:
            LOGGER.warning("a %s b", value)
            log_event(LOGGER, "x", field=f"[{value}]", keys={value: value})
            assert value not in Path(folder, "db").read_bytes().decode("latin-1")
        finally:
            setup.close()


def test_log_4_a_record_that_cannot_be_stored_safely_is_dropped_and_counted_not_raised(
    logs: Setup,
) -> None:
    log_event(LOGGER, "x", broken=object())  # type: ignore[arg-type]
    malformed = LOGGER.makeRecord(LOGGER.name, logging.WARNING, "", 0, "%d items", ("x",), None)
    logs.handler.handle(malformed)  # given straight to the handler: pytest's own would re-raise
    log_event(LOGGER, "fine", n=1)
    assert [row.event for row in logs.rows()] == ["fine"]
    assert logs.handler.dropped == 2
    assert logs.handler.failure is None


def test_log_4_a_long_message_is_cut_and_very_large_fields_are_replaced(logs: Setup) -> None:
    LOGGER.warning("m" * (MAX_MESSAGE_CHARS + 100))
    log_event(LOGGER, "big", blob="b" * (MAX_FIELDS_CHARS + 1))
    first, second = logs.rows()
    assert len(first.message) == MAX_MESSAGE_CHARS
    assert second.fields == {"truncated": True}


def test_log_4_a_handler_level_keeps_the_quieter_records_out(tmp_path: Path) -> None:
    setup = Setup(tmp_path / "db", Redactor([]), level=logging.WARNING)
    try:
        log_event(LOGGER, "quiet")
        log_event(LOGGER, "loud", logging.WARNING)
        assert [row.event for row in setup.rows()] == ["loud"]
    finally:
        setup.close()


def test_log_4_the_table_lives_in_the_same_private_file_as_the_audit_log_and_the_tasks(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    audit = SqliteAuditLog(path, Redactor([]))
    tasks = SqliteTaskStore(path, Redactor([]))
    setup = Setup(path, Redactor([]))
    try:
        log_event(LOGGER, "x")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        tables = {
            name
            for (name,) in sqlite3.connect(path).execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"logs", "audit_events", "tasks"} <= tables
    finally:
        setup.close()
        audit.close()
        tasks.close()


# LOG 5: expiry


def test_log_5_rows_older_than_the_age_are_deleted_and_newer_ones_stay(tmp_path: Path) -> None:
    setup = Setup(tmp_path / "db", Redactor([]))
    try:
        day = 86_400_000
        for age_days in (45, 31, 29, 1):
            record = LOGGER.makeRecord(LOGGER.name, logging.INFO, "", 0, "x", (), None)
            record.created = (NOW - age_days * day) / 1000
            LOGGER.handle(record)
        deleted = setup.handler.trim(Timestamp(NOW), max_age_days=30, keep_newest=100)
        assert deleted == 2
        ages = [(NOW - row.at.millis) // day for row in setup.rows()]
        assert ages == [29, 1]
    finally:
        setup.close()


def test_log_5_never_more_than_the_newest_rows_are_kept(tmp_path: Path) -> None:
    setup = Setup(tmp_path / "db", Redactor([]))
    try:
        for number in range(10):
            log_event(LOGGER, "x", number=number)
        deleted = setup.handler.trim(Timestamp(int(time.time() * 1000)), 30, keep_newest=4)
        assert deleted == 6
        assert [row.fields["number"] for row in setup.rows()] == [6, 7, 8, 9]
        assert setup.handler.trim(Timestamp(int(time.time() * 1000)), 30, keep_newest=4) == 0
    finally:
        setup.close()


def test_log_5_trimming_never_touches_the_audit_log_or_the_task_records(tmp_path: Path) -> None:
    from agentos.core.task import Channel, Task, UserCommand
    from tests.support.clock import FixedClock

    path = tmp_path / "agentos.db"
    audit = SqliteAuditLog(path, Redactor([]))
    tasks = SqliteTaskStore(path, Redactor([]))
    setup = Setup(path, Redactor([]))
    try:
        task = Task.new(UserId.local(), UserCommand(Channel.CLI), "x", FixedClock(Timestamp(5)))
        tasks.insert(task)
        audit.append(
            AuditEvent(
                uuid.uuid7(),
                Timestamp(5),
                UserId.local(),
                task.id,
                Actor("user", "cli"),
                "task_started",
                "ok",
                {},
            )
        )
        log_event(LOGGER, "x")
        setup.handler.trim(Timestamp(NOW), max_age_days=1, keep_newest=0)
        assert setup.rows() == []
        assert len(audit.for_task(task.id)) == 1
        assert len(tasks.recent(UserId.local(), 5)) == 1
    finally:
        setup.close()
        audit.close()
        tasks.close()


# LOG 8: a log that cannot be written never gets in the way


def test_log_8_a_database_that_fails_gives_one_failure_note_and_the_logging_code_carries_on(
    tmp_path: Path,
) -> None:
    setup = Setup(tmp_path / "db", Redactor([]))
    setup.handler.close()  # the file goes away under it
    log_event(LOGGER, "one")
    first = setup.handler.failure
    assert first is not None
    log_event(LOGGER, "two")
    assert setup.handler.failure == first
    assert setup.handler.dropped == 2
    LOGGER.removeHandler(setup.handler)


def test_log_8_a_locked_database_costs_the_caller_only_a_short_wait(tmp_path: Path) -> None:
    setup = Setup(tmp_path / "db", Redactor([]))
    other = sqlite3.connect(tmp_path / "db", isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        began = time.monotonic()
        log_event(LOGGER, "blocked")
        took = time.monotonic() - began
    finally:
        other.execute("ROLLBACK")
        other.close()
    try:
        assert took < 2.0
        assert setup.handler.failure is not None
        assert setup.handler.dropped == 1
    finally:
        setup.close()


def test_log_8_a_file_that_cannot_be_opened_is_a_log_store_error_naming_the_path(
    tmp_path: Path,
) -> None:
    (tmp_path / "folder").mkdir()
    with pytest.raises(LogStoreError, match="folder"):
        SqliteLogHandler(tmp_path / "folder", Redactor([]))


# reading


def test_log_6_recent_gives_the_newest_rows_oldest_first_for_one_task_and_a_level(
    logs: Setup,
) -> None:
    first, second = TaskId.new(), TaskId.new()
    for task, name, level in (
        (first, "a", logging.INFO),
        (second, "b", logging.WARNING),
        (first, "c", logging.ERROR),
        (second, "d", logging.INFO),
        (first, "e", logging.WARNING),
    ):
        token = bind_task(task, UserId.local(), "main")
        try:
            log_event(LOGGER, name, level)
        finally:
            unbind(token)
    assert [r.event for r in logs.handler.recent(None, None, 10)] == list("abcde")
    assert [r.event for r in logs.handler.recent(None, None, 2)] == ["d", "e"]
    assert [r.event for r in logs.handler.recent(first, None, 10)] == ["a", "c", "e"]
    assert [r.event for r in logs.handler.recent(first, "warning", 10)] == ["c", "e"]
    assert [r.event for r in logs.handler.recent(None, "ERROR", 10)] == ["c"]
    assert logs.handler.recent(None, None, 0) == []


def test_web_21_recent_can_skip_the_newest_rows_and_keep_to_a_time_range(logs: Setup) -> None:
    for second, name in enumerate("abcde"):
        record = logging.LogRecord("agentos.test", logging.INFO, __file__, 1, name, None, None)
        record.created = 1000 + second
        logs.handler.emit(record)

    rows = [r.message for r in logs.handler.recent(None, None, 2, offset=2)]
    assert rows == ["b", "c"]
    assert [r.message for r in logs.handler.recent(None, None, 9, offset=4)] == ["a"]
    assert [r.message for r in logs.handler.recent(None, None, 9, offset=5)] == []
    inside = logs.handler.recent(
        None, None, 9, since=Timestamp(1_001_000), until=Timestamp(1_003_000)
    )
    assert [r.message for r in inside] == ["b", "c", "d"]
    assert [r.message for r in logs.handler.recent(None, None, 9, since=Timestamp(1_004_000))] == [
        "e"
    ]
    assert [r.message for r in logs.handler.recent(None, None, 9, until=Timestamp(1_000_000))] == [
        "a"
    ]


def test_log_6_an_unknown_level_name_is_refused(logs: Setup) -> None:
    with pytest.raises(LogStoreError, match="level"):
        logs.handler.recent(None, "loud", 5)


def test_log_4_fields_of_exactly_the_limit_are_kept_and_one_character_more_is_replaced(
    logs: Setup,
) -> None:
    import json

    overhead = len(json.dumps({"blob": ""}))
    log_event(LOGGER, "exact", blob="b" * (MAX_FIELDS_CHARS - overhead))
    log_event(LOGGER, "over", blob="b" * (MAX_FIELDS_CHARS - overhead + 1))
    exact, over = logs.rows()
    assert len(json.dumps(exact.fields)) == MAX_FIELDS_CHARS
    assert exact.fields != {"truncated": True}
    assert over.fields == {"truncated": True}


def test_log_6_asking_for_one_row_gives_the_newest_one(logs: Setup) -> None:
    for name in ("a", "b", "c"):
        log_event(LOGGER, name)
    assert [row.event for row in logs.handler.recent(None, None, 1)] == ["c"]


# SRV 20, 21: spend totals


def test_srv_20_spend_since_adds_the_cost_of_model_calls_from_that_time_on(logs: Setup) -> None:
    now = int(time.time() * 1000)
    for cost in (0.25, 0.5, None):
        log_event(LOGGER, "model_call", model="m", cost=cost)
    log_event(LOGGER, "tool_call", tool="t", cost=100.0)
    assert logs.handler.spend_since(Timestamp(now - 1000)) == Decimal("0.75")
    assert logs.handler.spend_since(Timestamp(now + 60_000)) == 0


def test_srv_20_spend_since_with_no_costed_calls_is_zero(logs: Setup) -> None:
    log_event(LOGGER, "model_call", model="m", cost=None)
    assert logs.handler.spend_since(Timestamp(0)) == 0


# SRV 22: counts for /metrics


def test_srv_22_model_calls_since_adds_up_calls_tokens_and_latency_from_that_time_on(
    logs: Setup,
) -> None:
    now = int(time.time() * 1000)
    log_event(LOGGER, "model_call", tokens_in=10, tokens_out=5, latency_ms=100)
    log_event(LOGGER, "model_call", tokens_in=None, tokens_out=None, latency_ms=50)
    log_event(LOGGER, "tool_call", tokens_in=999, tokens_out=999, latency_ms=999)
    calls = logs.handler.model_calls_since(Timestamp(now - 1000))
    assert (calls.count, calls.tokens_in, calls.tokens_out, calls.latency_ms) == (2, 10, 5, 150)
    assert logs.handler.model_calls_since(Timestamp(now + 60_000)).count == 0


def test_srv_22_errors_since_counts_error_records_and_worse_only(logs: Setup) -> None:
    now = int(time.time() * 1000)
    log_event(LOGGER, "a", logging.WARNING)
    log_event(LOGGER, "b", logging.ERROR)
    log_event(LOGGER, "c", logging.CRITICAL)
    assert logs.handler.errors_since(Timestamp(now - 1000)) == 2
    assert logs.handler.errors_since(Timestamp(now + 60_000)) == 0
