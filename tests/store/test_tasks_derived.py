"""Acceptance tests for data derived from Google in the task store (docs/PLAN.md, GMCP 7, 8)."""

import sqlite3
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.derived import DERIVED_TTL_MILLIS, DerivedSource
from agentos.core.ids import UserId
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, Succeeded, Task, TaskStoreError, UserCommand
from agentos.core.time import Timestamp
from agentos.store.tasks import SqliteTaskStore
from tests.support.clock import FixedClock

ALICE = UserId("alice")
T0 = 1_766_000_000_000
REPLY = "Your 3 unread mails are from Dana about the budget"


def finished_task(store: SqliteTaskStore, clock: FixedClock, reply: str = REPLY) -> Task:
    task = Task.new(ALICE, UserCommand(Channel.CLI), "read my mail", clock)
    store.insert(task)
    done = task.finish(Succeeded(reply), clock)
    store.finish(done)
    return done


def open_store(path: Path, clock: FixedClock) -> SqliteTaskStore:
    return SqliteTaskStore(path, Redactor([]), clock)


def test_gmcp_7_a_derived_outcome_reads_normally_until_it_expires(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS - 1)
    assert store.get(ALICE, done.id) == done


def test_gmcp_7_an_expired_derived_outcome_is_hidden_on_read(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS)
    for task in (store.get(ALICE, done.id), *store.recent(ALICE, 5)):
        assert task is not None
        assert isinstance(task.status, Succeeded)
        assert REPLY not in task.status.reply
        assert "expired" in task.status.reply
        assert task.id == done.id
        assert task.input == "read my mail"


def test_gmcp_7_an_unmarked_outcome_never_expires(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    done = finished_task(store, clock)
    clock.advance(10 * DERIVED_TTL_MILLIS)
    store.sweep(clock.now())
    assert store.get(ALICE, done.id) == done


def test_gmcp_7_the_sweep_deletes_expired_text_and_keeps_the_rest(tmp_path: Path) -> None:
    path = tmp_path / "a.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    old = finished_task(store, clock, "old google text")
    store.mark_derived(old.id, DerivedSource.GOOGLE_DRIVE)
    clock.advance(DERIVED_TTL_MILLIS // 2)
    young = finished_task(store, clock, "young google text")
    store.mark_derived(young.id, DerivedSource.GOOGLE_DRIVE)
    plain = finished_task(store, clock, "plain text")
    clock.advance(DERIVED_TTL_MILLIS // 2)

    assert store.sweep(clock.now()) == 1

    raw = sqlite3.connect(path)
    rows = dict(raw.execute("SELECT id, outcome FROM tasks"))
    assert rows[str(old.id)] is None
    assert rows[str(young.id)] == "young google text"
    assert rows[str(plain.id)] == "plain text"
    assert store.get(ALICE, old.id) is not None
    assert store.get(ALICE, young.id) == young
    assert store.sweep(clock.now()) == 0


def test_gmcp_7_a_swept_outcome_still_reads_as_expired(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS)
    store.sweep(clock.now())
    read = store.get(ALICE, done.id)
    assert read is not None
    assert isinstance(read.status, Succeeded)
    assert "expired" in read.status.reply


def test_gmcp_7_marking_a_task_that_has_no_outcome_is_refused(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    running = Task.new(ALICE, UserCommand(Channel.CLI), "x", clock)
    store.insert(running)
    unknown = Task.new(ALICE, UserCommand(Channel.CLI), "y", clock)
    for task_id in (running.id, unknown.id):
        with pytest.raises(TaskStoreError):
            store.mark_derived(task_id, DerivedSource.GOOGLE_GMAIL)


def test_gmcp_7_marking_again_does_not_extend_the_time_to_live(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = open_store(tmp_path / "a.db", clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS - 1)
    with pytest.raises(TaskStoreError):
        store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(1)
    read = store.get(ALICE, done.id)
    assert isinstance(read, Task)
    assert isinstance(read.status, Succeeded)
    assert REPLY not in read.status.reply


@given(
    mark_offset=st.integers(min_value=0, max_value=10**9),
    reads=st.lists(st.integers(min_value=0, max_value=3 * DERIVED_TTL_MILLIS), max_size=6),
)
@settings(max_examples=40, deadline=None)
def test_gmcp_7_a_restart_neither_loses_nor_extends_the_time_to_live(
    tmp_path_factory: pytest.TempPathFactory, mark_offset: int, reads: list[int]
) -> None:
    path = tmp_path_factory.mktemp("restart") / "a.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    done = finished_task(store, clock)
    clock.advance(mark_offset)
    marked_at = clock.now().millis
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    for after in reads:
        store.close()
        clock.set(Timestamp(marked_at + after))
        store = open_store(path, clock)
        read = store.get(ALICE, done.id)
        assert isinstance(read, Task)
        assert isinstance(read.status, Succeeded)
        assert (REPLY in read.status.reply) == (after < DERIVED_TTL_MILLIS)
    store.close()


def test_gmcp_7_a_file_from_before_the_tags_opens_and_keeps_its_tasks(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    done = finished_task(store, clock)
    store.close()
    raw = sqlite3.connect(path)
    raw.execute("ALTER TABLE tasks DROP COLUMN derived_source")
    raw.execute("ALTER TABLE tasks DROP COLUMN derived_expires_at")
    raw.commit()
    raw.close()
    reopened = open_store(path, clock)
    assert reopened.get(ALICE, done.id) == done
    reopened.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)


def test_gmcp_8_google_text_is_found_only_as_a_tagged_expiring_row(tmp_path: Path) -> None:
    path = tmp_path / "a.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    store.close()

    raw = sqlite3.connect(path)
    tables = [r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert "tasks" in tables
    found = 0
    for table in tables:
        cursor = raw.execute(f'SELECT * FROM "{table}"')
        names = [d[0] for d in cursor.description]
        for row in cursor:
            if any(isinstance(v, str) and "Dana" in v for v in row):
                found += 1
                assert table == "tasks"
                fields = dict(zip(names, row, strict=True))
                assert fields["derived_source"] == "google_gmail"
                assert fields["derived_expires_at"] == T0 + DERIVED_TTL_MILLIS
    assert found == 1


def test_gmcp_8_after_the_sweep_no_table_holds_the_text(tmp_path: Path) -> None:
    path = tmp_path / "a.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    done = finished_task(store, clock)
    store.mark_derived(done.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS)
    store.sweep(clock.now())
    store.close()
    assert b"Dana" not in path.read_bytes()


def test_gmcp_7_an_expired_task_does_not_show_what_was_refused(tmp_path: Path) -> None:
    path = tmp_path / "a.db"
    clock = FixedClock(Timestamp(T0))
    store = open_store(path, clock)
    task = Task.new(ALICE, UserCommand(Channel.CLI), "read my mail", clock)
    store.insert(task)
    store.finish(task.finish(Succeeded(REPLY, "the user refused sending Dana's budget"), clock))
    store.mark_derived(task.id, DerivedSource.GOOGLE_GMAIL)
    clock.advance(DERIVED_TTL_MILLIS)

    for listed in (store.get(ALICE, task.id), *store.recent(ALICE, 5)):
        assert listed is not None
        assert isinstance(listed.status, Succeeded)
        assert listed.status.denied is None
    store.sweep(clock.now())
    assert sqlite3.connect(path).execute("SELECT denied FROM tasks").fetchone() == (None,)
