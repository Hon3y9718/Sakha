"""Acceptance tests for the SQLite order store (docs/PLAN.md, SCHED 7, 8)."""

import sqlite3
import tempfile
import uuid
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Actor, AuditEvent
from agentos.core.ids import UserId
from agentos.core.orders import OrderState, OrderStoreError, RunOutcome, StandingOrder
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import FromOrder, Task
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.orders import SqliteOrderStore
from agentos.store.tasks import SqliteTaskStore
from tests.support.clock import FixedClock

NO_SECRETS = Redactor([])
T0 = 1_766_000_000_000
ALICE, BOB = UserId("alice"), UserId("bob")
CLOCK = FixedClock(Timestamp(T0))


def make(
    name: str = "morning", user: UserId = ALICE, text: str = "list the calendar"
) -> StandingOrder:
    return StandingOrder.new(user, name, text, "every day at 8:30", "UTC", CLOCK)


def test_sched_7_orders_survive_reopening_and_each_user_sees_only_their_own(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    first, second, bobs = make("first"), make("second"), make("first", BOB)
    for order in (first, second, bobs):
        store.add(order)
    store.close()

    reopened = SqliteOrderStore(path, NO_SECRETS)
    assert reopened.list(ALICE) == [first, second]
    assert reopened.list(BOB) == [bobs]
    assert reopened.list(UserId("nobody")) == []
    assert reopened.find(ALICE, "second") == second
    assert reopened.find(BOB, "second") is None
    assert reopened.find(ALICE, "missing") is None


def test_sched_7_a_duplicate_name_for_the_same_user_is_refused_and_changes_nothing(
    tmp_path: Path,
) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    original = make("same", text="the original")
    store.add(original)
    with pytest.raises(OrderStoreError):
        store.add(make("same", text="another"))
    store.add(make("same", BOB))
    assert store.list(ALICE) == [original]


def test_sched_7_pause_and_resume_change_only_that_order_and_survive_reopening(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    one, two, bobs = make("one"), make("two"), make("one", BOB)
    for order in (one, two, bobs):
        store.add(order)
    store.set_enabled(ALICE, "one", False)
    store.close()

    store = SqliteOrderStore(path, NO_SECRETS)
    assert [o.enabled for o in store.list(ALICE)] == [False, True]
    assert store.list(BOB) == [bobs]
    store.set_enabled(ALICE, "one", True)
    assert store.list(ALICE) == [one, two]


def test_sched_7_pausing_resuming_or_deleting_an_unknown_name_raises(tmp_path: Path) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    store.add(make("mine", BOB))
    for act in (
        lambda: store.set_enabled(ALICE, "mine", False),
        lambda: store.set_enabled(ALICE, "ghost", True),
        lambda: store.delete(ALICE, "mine"),
    ):
        with pytest.raises(OrderStoreError):
            act()
    assert [o.enabled for o in store.list(BOB)] == [True]


def test_sched_7_delete_removes_only_that_order_and_its_name_can_be_used_again(
    tmp_path: Path,
) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    gone, kept, bobs = make("gone"), make("kept"), make("gone", BOB)
    for order in (gone, kept, bobs):
        store.add(order)
    store.delete(ALICE, "gone")
    assert store.list(ALICE) == [kept]
    assert store.list(BOB) == [bobs]
    store.add(make("gone"))
    assert [o.name for o in store.list(ALICE)] == ["kept", "gone"]


def test_sched_7_a_new_order_has_no_run_state(tmp_path: Path) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    order = make()
    store.add(order)
    assert store.state(order.id) == OrderState(None, None, 0)


def test_sched_7_run_state_is_kept_across_reopening_and_failures_count_in_a_row(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    order, other = make(), make("other")
    store.add(order)
    store.add(other)
    store.record_run(order.id, Timestamp(T0 + 10), RunOutcome.FAILED, 100, Timestamp(T0 + 11))
    store.record_run(order.id, Timestamp(T0 + 20), RunOutcome.FAILED, 50, Timestamp(T0 + 21))
    assert store.state(order.id) == OrderState(Timestamp(T0 + 20), RunOutcome.FAILED, 2)
    store.close()

    store = SqliteOrderStore(path, NO_SECRETS)
    assert store.state(order.id) == OrderState(Timestamp(T0 + 20), RunOutcome.FAILED, 2)
    assert store.state(other.id) == OrderState(None, None, 0)
    store.record_run(order.id, Timestamp(T0 + 30), RunOutcome.SUCCEEDED, 10, Timestamp(T0 + 31))
    assert store.state(order.id) == OrderState(Timestamp(T0 + 30), RunOutcome.SUCCEEDED, 0)
    store.record_run(order.id, Timestamp(T0 + 40), RunOutcome.CANCELLED, 0, Timestamp(T0 + 41))
    store.record_run(order.id, Timestamp(T0 + 50), RunOutcome.FAILED, 0, Timestamp(T0 + 51))
    assert store.state(order.id).failures == 1


def test_sched_7_resuming_an_order_starts_its_failures_in_a_row_again(tmp_path: Path) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    order = make()
    store.add(order)
    store.record_run(order.id, Timestamp(T0), RunOutcome.FAILED, 1, Timestamp(T0))
    store.set_enabled(ALICE, "morning", False)
    assert store.state(order.id).failures == 1
    store.set_enabled(ALICE, "morning", True)
    assert store.state(order.id) == OrderState(Timestamp(T0), RunOutcome.FAILED, 0)


def test_sched_7_tokens_are_counted_per_user_from_a_moment_on_and_outlive_a_delete(
    tmp_path: Path,
) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    mine, bobs = make("a"), make("a", BOB)
    store.add(mine)
    store.add(bobs)
    store.record_run(mine.id, Timestamp(T0), RunOutcome.SUCCEEDED, 100, Timestamp(T0 + 1))
    store.record_run(mine.id, Timestamp(T0 + 10), RunOutcome.SUCCEEDED, 20, Timestamp(T0 + 11))
    store.record_run(bobs.id, Timestamp(T0 + 10), RunOutcome.SUCCEEDED, 7, Timestamp(T0 + 11))
    assert store.tokens_since(ALICE, Timestamp(T0 + 1)) == 120
    assert store.tokens_since(ALICE, Timestamp(T0 + 2)) == 20
    assert store.tokens_since(ALICE, Timestamp(T0 + 12)) == 0
    assert store.tokens_since(BOB, Timestamp(0)) == 7
    store.delete(ALICE, "a")
    assert store.tokens_since(ALICE, Timestamp(0)) == 120


def test_sched_7_a_closed_store_raises_instead_of_failing_silently(tmp_path: Path) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    order = make()
    store.add(order)
    store.close()
    for act in (
        lambda: store.add(make("two")),
        lambda: store.list(ALICE),
        lambda: store.find(ALICE, "morning"),
        lambda: store.set_enabled(ALICE, "morning", False),
        lambda: store.delete(ALICE, "morning"),
        lambda: store.state(order.id),
        lambda: store.record_run(order.id, Timestamp(T0), RunOutcome.FAILED, 1, Timestamp(T0)),
        lambda: store.tokens_since(ALICE, Timestamp(0)),
    ):
        with pytest.raises(OrderStoreError):
            act()


def test_sched_7_state_of_an_unknown_order_raises(tmp_path: Path) -> None:
    store = SqliteOrderStore(tmp_path / "agentos.db", NO_SECRETS)
    with pytest.raises(OrderStoreError):
        store.state(uuid.uuid7())
    with pytest.raises(OrderStoreError):
        store.record_run(uuid.uuid7(), Timestamp(T0), RunOutcome.FAILED, 1, Timestamp(T0))


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=8, max_size=20))
def test_sched_7_a_registered_secret_in_the_text_never_reaches_the_database_file(
    tail: str,
) -> None:
    secret = "K" + tail
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "agentos.db"
        store = SqliteOrderStore(path, Redactor([Secret(secret)]))
        store.add(make(text=f"use this key: {secret}"))
        store.close()
        assert secret.encode() not in path.read_bytes()


def test_sched_8_deleting_an_order_keeps_its_past_tasks_and_audit_records(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    orders = SqliteOrderStore(path, NO_SECRETS)
    tasks = SqliteTaskStore(path, NO_SECRETS)
    audit = SqliteAuditLog(path, NO_SECRETS)
    order = make()
    orders.add(order)
    task = Task.new(ALICE, FromOrder(order.id, order.name), "ran by the order", CLOCK)
    tasks.insert(task)
    event = AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(T0),
        user=ALICE,
        task=task.id,
        actor=Actor("agent", "tool-loop"),
        kind="task_started",
        outcome="ok",
        detail={},
    )
    audit.append(event)

    orders.delete(ALICE, "morning")

    assert orders.list(ALICE) == []
    assert tasks.recent(ALICE, 10) == [task]
    assert audit.for_task(task.id) == [event]


@given(st.lists(st.sampled_from(list(RunOutcome)), max_size=15))
def test_sched_7_failures_in_a_row_count_failed_runs_since_the_last_success_only(
    outcomes: list[RunOutcome],
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        store = SqliteOrderStore(Path(folder) / "agentos.db", NO_SECRETS)
        order = make()
        store.add(order)
        expected = 0
        for i, outcome in enumerate(outcomes):
            at = Timestamp(T0 + i)
            store.record_run(order.id, at, outcome, 1, at)
            if outcome is RunOutcome.FAILED:
                expected += 1
            elif outcome is RunOutcome.SUCCEEDED:
                expected = 0
        state = store.state(order.id)
        assert state.failures == expected
        assert state.last_outcome == (outcomes[-1] if outcomes else None)
        store.close()


@pytest.mark.parametrize("outcome", list(RunOutcome))
def test_sched_7_every_outcome_reads_back_exactly_after_reopening(
    tmp_path: Path, outcome: RunOutcome
) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    order = make()
    store.add(order)
    store.record_run(order.id, Timestamp(T0), outcome, 3, Timestamp(T0))
    store.close()
    reopened = SqliteOrderStore(path, NO_SECRETS)
    assert reopened.state(order.id).last_outcome is outcome
    reopened.close()


def test_sched_7_an_unknown_stored_outcome_raises_when_read(tmp_path: Path) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    order = make()
    store.add(order)
    store.close()
    db = sqlite3.connect(path)
    db.execute("UPDATE orders SET last_outcome = 'bogus'")
    db.commit()
    db.close()
    reopened = SqliteOrderStore(path, NO_SECRETS)
    with pytest.raises(OrderStoreError):
        reopened.state(order.id)
    reopened.close()


def test_sched_11_the_time_an_order_was_resumed_is_kept_and_survives_reopening(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agentos.db"
    store = SqliteOrderStore(path, NO_SECRETS)
    order = make()
    store.add(order)
    assert store.state(order.id).resumed_at is None
    store.set_enabled(ALICE, "morning", False)
    assert store.state(order.id).resumed_at is None
    store.set_enabled(ALICE, "morning", True, Timestamp(T0 + 500))
    store.close()
    again = SqliteOrderStore(path, NO_SECRETS)
    assert again.state(order.id).resumed_at == Timestamp(T0 + 500)
    again.set_enabled(ALICE, "morning", False)
    assert again.state(order.id).resumed_at == Timestamp(T0 + 500)
    again.set_enabled(ALICE, "morning", True, Timestamp(T0 + 900))
    assert again.state(order.id).resumed_at == Timestamp(T0 + 900)
