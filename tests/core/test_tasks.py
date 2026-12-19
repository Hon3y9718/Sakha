"""Acceptance tests for tasks, ids and clocks (docs/PLAN.md, TASK 1-9)."""

import logging
import time
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.ids import TaskId, TaskIdError, UserId, UserIdError
from agentos.core.task import (
    AlreadyFinishedError,
    Cancelled,
    Channel,
    EmptyInputError,
    Failed,
    InputTooLargeError,
    NotTerminalError,
    Running,
    Succeeded,
    Task,
    TaskStatus,
    UserCommand,
)
from agentos.core.time import SystemClock, Timestamp
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000
LIMIT = 102_400
CLI = UserCommand(Channel.CLI)


def new_task(text: str, clock: FixedClock) -> Task:
    return Task.new(UserId.local(), CLI, text, clock)


# TASK 1


def test_task_1_ids_are_distinct_and_time_ordered() -> None:
    ids = [TaskId.new() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    assert all(a < b for a, b in pairwise(ids))


def test_task_1_ids_are_uuid_v7() -> None:
    task_id = TaskId.new()
    assert task_id.value.version == 7
    text = str(task_id)
    assert len(text) == 36
    assert text[14] == "7"


def test_task_1_printed_id_parses_back() -> None:
    task_id = TaskId.new()
    assert TaskId.parse(str(task_id)) == task_id


# TASK 2


def test_task_2_rejects_non_ids_and_names_the_input() -> None:
    valid = str(TaskId.new())
    bad = [
        "",
        "abc",
        "g" + valid[1:],
        valid + "0",
        "550e8400-e29b-41d4-a716-446655440000",  # a valid UUID, but v4
        valid.replace("-", ""),  # same id, different spelling
        "{" + valid + "}",
        "urn:uuid:" + valid,
    ]
    for text in bad:
        with pytest.raises(TaskIdError) as caught:
            TaskId.parse(text)
        assert caught.value.input == text
        assert repr(text) in str(caught.value)


@given(st.text())
def test_task_2_parse_returns_an_id_or_raises_task_id_error(text: str) -> None:
    try:
        parsed = TaskId.parse(text)
    except TaskIdError:
        return
    assert parsed.value.version == 7
    assert TaskId.parse(str(parsed)) == parsed


# TASK 3


def test_task_3_local_user() -> None:
    assert UserId.local().value == "local"


@pytest.mark.parametrize("text", ["", " ", "\t\n"])
def test_task_3_rejects_blank_user_ids(text: str) -> None:
    with pytest.raises(UserIdError):
        UserId(text)


def test_task_3_accepts_a_named_user() -> None:
    assert UserId("alice").value == "alice"


# TASK 4


def test_task_4_system_clock_matches_os_clock() -> None:
    os_millis = int(time.time() * 1000)
    assert abs(SystemClock().now().millis - os_millis) <= 1_000


# TASK 5


def test_task_5_new_task_is_running_with_input_as_typed() -> None:
    clock = FixedClock(Timestamp(T0))
    user = UserId("alice")
    text = "  summarize my inbox\n"
    task = Task.new(user, CLI, text, clock)
    assert task.status == Running()
    assert task.created_at == Timestamp(T0)
    assert task.finished_at is None
    assert task.user == user
    assert task.origin == CLI
    assert task.input == text


def test_task_5_each_task_gets_its_own_id() -> None:
    clock = FixedClock(Timestamp(T0))
    assert new_task("one", clock).id != new_task("two", clock).id


# TASK 6


@pytest.mark.parametrize("text", ["", " ", "\n\t  \r\n"])
def test_task_6_rejects_empty_or_blank_input(text: str) -> None:
    with pytest.raises(EmptyInputError):
        new_task(text, FixedClock(Timestamp(T0)))


# TASK 7


@pytest.mark.parametrize(
    "status",
    [Succeeded("done"), Failed("model error"), Cancelled()],
)
def test_task_7_finish_sets_terminal_status_and_time(status: TaskStatus) -> None:
    clock = FixedClock(Timestamp(T0))
    task = new_task("do it", clock)
    clock.advance(1_500)
    finished = task.finish(status, clock)
    assert finished.status == status
    assert finished.finished_at == Timestamp(T0 + 1_500)
    assert finished.id == task.id
    assert finished.input == task.input
    assert finished.created_at == task.created_at


def test_task_7_finishing_with_running_is_an_error() -> None:
    clock = FixedClock(Timestamp(T0))
    task = new_task("do it", clock)
    with pytest.raises(NotTerminalError):
        task.finish(Running(), clock)
    assert task.status == Running()
    assert task.finished_at is None


def test_task_7_finishing_twice_is_an_error_and_keeps_the_first_outcome() -> None:
    clock = FixedClock(Timestamp(T0))
    finished = new_task("do it", clock).finish(Cancelled(), clock)
    clock.advance(10)
    with pytest.raises(AlreadyFinishedError):
        finished.finish(Succeeded("late"), clock)
    assert finished.status == Cancelled()
    assert finished.finished_at == Timestamp(T0)


# TASK 8


def test_task_8_clock_moved_back_clamps_and_warns(caplog: pytest.LogCaptureFixture) -> None:
    clock = FixedClock(Timestamp(T0))
    task = new_task("do it", clock)
    clock.set(Timestamp(T0 - 60_000))
    with caplog.at_level(logging.WARNING):
        finished = task.finish(Cancelled(), clock)
    assert finished.finished_at == Timestamp(T0)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert str(T0) in message
    assert str(T0 - 60_000) in message


def test_task_8_normal_finish_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    clock = FixedClock(Timestamp(T0))
    task = new_task("do it", clock)
    clock.advance(1)
    with caplog.at_level(logging.WARNING):
        finished = task.finish(Cancelled(), clock)
    assert finished.finished_at == Timestamp(T0 + 1)
    assert not caplog.records


def test_task_8_finish_in_the_same_millisecond_does_not_warn(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FixedClock(Timestamp(T0))
    task = new_task("do it", clock)
    with caplog.at_level(logging.WARNING):
        finished = task.finish(Cancelled(), clock)
    assert finished.finished_at == Timestamp(T0)
    assert not caplog.records


# TASK 9


def test_task_9_accepts_input_of_exactly_100_kib() -> None:
    text = "a" * LIMIT
    assert new_task(text, FixedClock(Timestamp(T0))).input == text


def test_task_9_rejects_input_one_byte_over_with_its_size() -> None:
    with pytest.raises(InputTooLargeError) as caught:
        new_task("a" * (LIMIT + 1), FixedClock(Timestamp(T0)))
    assert caught.value.size == LIMIT + 1
    assert caught.value.max == LIMIT
    assert "102401" in str(caught.value)


def test_task_9_accepts_multibyte_input_of_exactly_100_kib() -> None:
    # 34,133 three-byte characters plus one ASCII byte is 102,400 bytes.
    text = "€" * 34_133 + "a"
    assert len(text.encode()) == LIMIT
    assert new_task(text, FixedClock(Timestamp(T0))).input == text


def test_task_9_rejects_a_multibyte_character_crossing_the_limit() -> None:
    # 102,398 ASCII bytes plus one three-byte character is 102,401 bytes.
    text = "a" * 102_398 + "€"
    with pytest.raises(InputTooLargeError) as caught:
        new_task(text, FixedClock(Timestamp(T0)))
    assert caught.value.size == LIMIT + 1


def test_task_9_counts_bytes_not_characters() -> None:
    # 34,134 three-byte characters is 102,402 bytes but only 34,134 characters.
    with pytest.raises(InputTooLargeError) as caught:
        new_task("€" * 34_134, FixedClock(Timestamp(T0)))
    assert caught.value.size == 102_402
