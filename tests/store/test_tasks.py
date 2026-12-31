"""Acceptance tests for the SQLite task store (docs/PLAN.md, AUD 6, 10, 11)."""

import sqlite3
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.devices import DeviceKind
from agentos.core.ids import UserId
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Origin,
    Sender,
    Succeeded,
    Task,
    TaskStoreError,
    UserCommand,
)
from agentos.core.time import Timestamp
from agentos.store.tasks import SqliteTaskStore
from tests.support.clock import FixedClock

NO_SECRETS = Redactor([])
CLI = UserCommand(Channel.CLI)
T0 = 1_766_000_000_000
ALICE, BOB = UserId("alice"), UserId("bob")


def new_task(clock: FixedClock, user: UserId = ALICE, text: str = "do it") -> Task:
    return Task.new(user, CLI, text, clock)


# AUD 6


def test_aud_6_tasks_and_outcomes_come_back_exactly_newest_first_for_one_user(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(path, NO_SECRETS)

    texts = ["  spaced\nand caf" + chr(0xE9), "second", "third", "fourth"]
    created: list[Task] = []
    for text in texts:
        created.append(new_task(clock, ALICE, text))
        store.insert(created[-1])
        clock.advance(10)
    bobs = new_task(clock, BOB, "bob's task")
    store.insert(bobs)
    newest = new_task(clock, ALICE, "still running")
    store.insert(newest)

    outcomes = [Succeeded("all done\nwith details"), Failed("model error"), Cancelled()]
    finished: list[Task] = []
    for task, status in zip(created, outcomes, strict=False):
        clock.advance(5)
        finished.append(task.finish(status, clock))
        store.finish(finished[-1])
    store.close()

    reopened = SqliteTaskStore(path, NO_SECRETS)
    assert reopened.recent(ALICE, 10) == [newest, created[3], *reversed(finished)]
    assert reopened.recent(BOB, 10) == [bobs]
    assert reopened.recent(UserId("nobody"), 10) == []


@given(
    st.lists(st.tuples(st.integers(0, 2), st.integers(0, 3)), max_size=12),
    st.integers(0, 2),
    st.integers(-2, 15),
)
def test_aud_6_recent_is_newest_first_per_user_and_capped_by_the_limit(
    steps: list[tuple[int, int]], who: int, limit: int
) -> None:
    users = [UserId("u0"), UserId("u1"), UserId("u2")]
    clock = FixedClock(Timestamp(T0))
    with tempfile.TemporaryDirectory() as folder:
        store = SqliteTaskStore(Path(folder) / "agentos.db", NO_SECRETS)
        tasks: list[Task] = []
        for user_index, pause in steps:
            clock.advance(pause)
            tasks.append(new_task(clock, users[user_index], f"task {len(tasks)}"))
            store.insert(tasks[-1])
        mine = [t for t in tasks if t.user == users[who]]
        expected = sorted(mine, key=lambda t: (t.created_at, tasks.index(t)), reverse=True)
        assert store.recent(users[who], limit) == expected[: max(limit, 0)]
        store.close()


# AUD 10


def test_aud_10_an_outcome_is_recorded_once_and_only_for_a_stored_finished_task(
    tmp_path: Path,
) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", NO_SECRETS)
    task = new_task(clock)
    store.insert(task)

    with pytest.raises(TaskStoreError):
        store.insert(task)  # the same task twice
    with pytest.raises(TaskStoreError):
        store.finish(task)  # not finished yet
    stranger = new_task(clock).finish(Cancelled(), clock)
    with pytest.raises(TaskStoreError):
        store.finish(stranger)  # never stored

    first = task.finish(Succeeded("first"), clock)
    store.finish(first)
    with pytest.raises(TaskStoreError):
        store.finish(task.finish(Failed("second"), clock))
    assert store.recent(ALICE, 10) == [first]


def test_aud_10_a_closed_store_raises_instead_of_failing_silently(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", NO_SECRETS)
    task = new_task(clock)
    store.close()
    for action in (
        lambda: store.insert(task),
        lambda: store.finish(task.finish(Cancelled(), clock)),
        lambda: store.recent(ALICE, 5),
    ):
        with pytest.raises(TaskStoreError):
            action()


def test_aud_10_a_task_that_already_has_an_outcome_cannot_be_inserted(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", NO_SECRETS)
    with pytest.raises(TaskStoreError):
        store.insert(new_task(clock).finish(Succeeded("done"), clock))
    assert store.recent(ALICE, 5) == []


# AUD 11


@given(
    st.text(alphabet="0123456789abcdef", min_size=16, max_size=32),
    st.sampled_from(["reply", "reason"]),
)
def test_aud_11_a_registered_secret_never_reaches_the_database_file(tail: str, where: str) -> None:
    secret = "K" + tail
    clock = FixedClock(Timestamp(T0))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "agentos.db"
        store = SqliteTaskStore(path, Redactor([Secret(secret)]))
        task = new_task(clock, ALICE, f"use this key: {secret}")
        store.insert(task)
        status = Succeeded(f"done with {secret}") if where == "reply" else Failed(secret)
        store.finish(task.finish(status, clock))
        stored = store.recent(ALICE, 1)
        store.close()
        assert secret.encode() not in path.read_bytes()
    assert "[REDACTED]" in repr(stored)


# SCHED 6


@given(
    st.one_of(
        st.just(UserCommand(Channel.CLI)),
        st.builds(
            FromOrder,
            st.uuids(),
            st.text(min_size=1, max_size=40).filter(str.isprintable),
        ),
    )
)
def test_sched_6_any_origin_comes_back_exactly(origin: Origin) -> None:
    clock = FixedClock(Timestamp(T0))
    with tempfile.TemporaryDirectory() as folder:
        store = SqliteTaskStore(Path(folder) / "agentos.db", NO_SECRETS)
        task = Task.new(ALICE, origin, "from somewhere", clock)
        store.insert(task)
        store.finish(task.finish(Succeeded("ok"), clock))
        assert [t.origin for t in store.recent(ALICE, 5)] == [origin]


# SRV 7


def test_srv_7_the_sender_of_an_api_task_is_stored_and_read_back_by_id(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", NO_SECRETS)
    sender = Sender("phone", DeviceKind.DEVICE)
    sent = Task.new(ALICE, UserCommand(Channel.API, sender), "from the phone", clock)
    typed = new_task(clock)
    store.insert(sent)
    store.insert(typed)
    assert store.get(ALICE, sent.id) == sent
    assert store.get(ALICE, typed.id) == typed
    assert store.get(BOB, sent.id) is None
    assert store.get(ALICE, Task.new(ALICE, CLI, "x", clock).id) is None
    assert [t.origin for t in store.recent(ALICE, 5)] == [typed.origin, sent.origin]


def test_srv_7_a_task_file_from_before_senders_existed_is_still_readable(tmp_path: Path) -> None:
    path = tmp_path / "agentos.db"
    db = sqlite3.connect(path)
    db.executescript(
        "CREATE TABLE tasks (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, "
        "user TEXT NOT NULL, origin TEXT NOT NULL, input TEXT NOT NULL, status TEXT NOT NULL, "
        "outcome TEXT, created_at INTEGER NOT NULL, finished_at INTEGER);"
    )
    task = new_task(FixedClock(Timestamp(T0)))
    db.execute(
        "INSERT INTO tasks (id, user, origin, input, status, created_at) "
        "VALUES (?, 'alice', 'cli', 'old', 'running', 1)",
        (str(task.id),),
    )
    db.commit()
    db.close()
    store = SqliteTaskStore(path, NO_SECRETS)
    [old] = store.recent(ALICE, 5)
    assert (old.input, old.origin) == ("old", CLI)


# SRV 22, 23: counts and a write check for /metrics and /health


def test_srv_22_outcomes_since_counts_finished_tasks_by_outcome_and_running_ones_apart(
    tmp_path: Path,
) -> None:
    clock = FixedClock(Timestamp(1000))
    store = SqliteTaskStore(tmp_path / "t.db", NO_SECRETS)
    for status, at in ((Succeeded("x"), 2000), (Succeeded("y"), 3000), (Failed("z"), 3000)):
        task = new_task(clock)
        store.insert(task)
        clock.set(Timestamp(at))
        store.finish(task.finish(status, clock))
    clock.set(Timestamp(1000))
    old = new_task(clock)
    store.insert(old)
    clock.set(Timestamp(500))
    store.finish(old.finish(Cancelled(), clock))
    clock.set(Timestamp(4000))
    store.insert(new_task(clock))
    assert store.outcomes_since(Timestamp(1500)) == {"succeeded": 2, "failed": 1}
    assert store.running_count() == 1


def test_srv_23_a_working_store_is_writable_and_a_closed_one_is_not(tmp_path: Path) -> None:
    store = SqliteTaskStore(tmp_path / "t.db", NO_SECRETS)
    assert store.writable()
    store.close()
    assert not store.writable()


def test_conn_56_a_task_that_ended_denied_comes_back_with_what_was_refused(
    tmp_path: Path,
) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", NO_SECRETS)
    task = new_task(clock)
    store.insert(task)
    finished = task.finish(Succeeded("please confirm", denied="delete /x/y"), clock)
    store.finish(finished)
    assert store.get(ALICE, task.id) == finished
    assert store.get(ALICE, task.id) != task.finish(Succeeded("please confirm"), clock)


def test_conn_56_what_was_refused_has_secrets_removed_before_it_is_stored(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(T0))
    store = SqliteTaskStore(tmp_path / "agentos.db", Redactor([Secret("hunter2hunter2")]))
    task = new_task(clock)
    store.insert(task)
    store.finish(task.finish(Succeeded("ok", denied="delete hunter2hunter2"), clock))
    found = store.get(ALICE, task.id)
    assert found is not None
    assert found.status == Succeeded("ok", denied="delete [REDACTED]")
