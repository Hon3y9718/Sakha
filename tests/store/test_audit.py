"""Acceptance tests for the SQLite audit log (docs/PLAN.md, AUD 3, 4, 5, 7, 8)."""

import sqlite3
import stat
import tempfile
import uuid
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Actor, AuditError, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor, Secret
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog

NO_SECRETS = Redactor([])


def event(
    task: TaskId | None,
    kind: str = "tool_called",
    detail: JsonObject | None = None,
    actor: Actor = Actor("agent", "tool-loop"),  # noqa: B008
) -> AuditEvent:
    return AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(1_766_000_000_000),
        user=UserId.local(),
        task=task,
        actor=actor,
        kind=kind,
        outcome="ok",
        detail=detail or {},
    )


# AUD 3


def test_aud_3_an_event_that_cannot_be_written_raises_and_stores_nothing(tmp_path: Path) -> None:
    path = tmp_path / "audit.db"
    task = TaskId.new()
    log = SqliteAuditLog(path, NO_SECRETS)
    stored = event(task, "task_started")
    log.append(stored)
    log.close()

    with pytest.raises(AuditError):
        log.append(event(task, "tool_called"))

    reopened = SqliteAuditLog(path, NO_SECRETS)
    assert reopened.for_task(task) == [stored]


# AUD 4


@pytest.mark.parametrize(
    "sql",
    ["UPDATE audit_events SET kind = 'forged'", "DELETE FROM audit_events"],
)
def test_aud_4_events_cannot_be_changed_or_deleted_through_sql(tmp_path: Path, sql: str) -> None:
    path = tmp_path / "audit.db"
    task = TaskId.new()
    log = SqliteAuditLog(path, NO_SECRETS)
    stored = event(task, detail={"tool": "shell"})
    log.append(stored)

    other = sqlite3.connect(path)
    with pytest.raises(sqlite3.DatabaseError):
        other.execute(sql)
    other.close()

    assert log.for_task(task) == [stored]


# AUD 5


def test_aud_5_events_survive_reopening_with_every_field_and_are_filtered_by_task(
    tmp_path: Path,
) -> None:
    path = tmp_path / "audit.db"
    first, second = TaskId.new(), TaskId.new()
    log = SqliteAuditLog(path, NO_SECRETS)
    appended = [
        event(
            first,
            "task_started",
            {"input": "caf" + chr(0xE9), "nested": {"n": [1, 2.5, None, True]}},
        ),
        event(second, "task_started"),
        event(None, "startup", actor=Actor("system", "")),
        event(first, "task_finished", actor=Actor("user", "local")),
    ]
    for item in appended:
        log.append(item)
    log.close()

    reopened = SqliteAuditLog(path, NO_SECRETS)
    assert reopened.for_task(first) == [appended[0], appended[3]]
    assert reopened.for_task(second) == [appended[1]]
    assert reopened.for_task(TaskId.new()) == []


@given(st.lists(st.tuples(st.integers(0, 2), st.text(max_size=10)), max_size=15))
def test_aud_5_each_tasks_events_come_back_in_the_order_they_were_appended(
    steps: list[tuple[int, str]],
) -> None:
    tasks = [TaskId.new() for _ in range(3)]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "audit.db"
        log = SqliteAuditLog(path, NO_SECRETS)
        appended = [event(tasks[i], "step", {"text": text}) for i, text in steps]
        for item in appended:
            log.append(item)
        log.close()
        reopened = SqliteAuditLog(path, NO_SECRETS)
        for task in tasks:
            assert reopened.for_task(task) == [e for e in appended if e.task == task]
        reopened.close()


# AUD 7


def test_aud_7_a_new_database_file_is_private_to_its_owner(tmp_path: Path) -> None:
    path = tmp_path / "audit.db"
    SqliteAuditLog(path, NO_SECRETS).append(event(TaskId.new()))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


# AUD 8


@given(
    st.text(alphabet="0123456789abcdef", min_size=16, max_size=32),
    st.sampled_from(["detail", "key", "actor"]),
)
def test_aud_8_a_registered_secret_never_reaches_the_database_file(tail: str, where: str) -> None:
    secret = "K" + tail
    detail: JsonObject = {"note": f"token={secret}", "list": [secret]}
    actor = Actor("agent", "tool-loop")
    if where == "key":
        detail = {secret: "value", "nested": {secret: [secret]}}
    elif where == "actor":
        actor = Actor("agent", secret)
    task = TaskId.new()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "audit.db"
        log = SqliteAuditLog(path, Redactor([Secret(secret)]))
        log.append(event(task, detail=detail, actor=actor))
        stored = log.for_task(task)
        log.close()
        assert secret.encode() not in path.read_bytes()
    assert "[REDACTED]" in repr(stored)


# MODEL 7


def test_model_7_events_that_belong_to_no_task_come_back_in_order_and_apart_from_tasks(
    tmp_path: Path,
) -> None:
    log = SqliteAuditLog(tmp_path / "audit.db", NO_SECRETS)
    task = TaskId.new()
    first, second = event(None, "model_changed"), event(None, "config_changed")
    for stored in (first, event(task, "task_started"), second):
        log.append(stored)
    assert log.without_task() == [first, second]
    assert [e.kind for e in log.for_task(task)] == ["task_started"]
