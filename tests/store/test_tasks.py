"""Acceptance tests for the SQLite task store (docs/PLAN.md, AUD 6, 10, 11)."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.ids import UserId
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Origin,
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
