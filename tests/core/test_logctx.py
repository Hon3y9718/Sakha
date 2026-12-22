"""Acceptance tests for the log context (docs/PLAN.md, LOG 1 and 2)."""

import asyncio
import logging
from collections.abc import Iterator

import pytest

from agentos.core.ids import TaskId, UserId
from agentos.core.logctx import bind_step, bind_task, log_event, unbind
from tests.support.logs import LogCapture


@pytest.fixture
def capture() -> Iterator[LogCapture]:
    handler = LogCapture()
    logger = logging.getLogger("agentos.test.logctx")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)


LOGGER = logging.getLogger("agentos.test.logctx")


def stamped(record: logging.LogRecord) -> tuple[object, object, object, object]:
    return (
        getattr(record, "task_id"),  # noqa: B009
        getattr(record, "user"),  # noqa: B009
        getattr(record, "agent"),  # noqa: B009
        getattr(record, "step"),  # noqa: B009
    )


def test_log_2_nothing_bound_means_every_field_is_none(capture: LogCapture) -> None:
    LOGGER.info("hello")
    assert stamped(capture.records[0]) == (None, None, None, None)


def test_log_2_a_bound_task_stamps_the_task_user_and_agent_and_no_step_yet(
    capture: LogCapture,
) -> None:
    task = TaskId.new()
    token = bind_task(task, UserId.local(), "research")
    try:
        LOGGER.info("inside")
    finally:
        unbind(token)
    LOGGER.info("outside")
    assert stamped(capture.records[0]) == (str(task), "local", "research", None)
    assert stamped(capture.records[1]) == (None, None, None, None)


def test_log_2_a_step_is_added_to_what_follows_and_goes_away_with_the_task(
    capture: LogCapture,
) -> None:
    token = bind_task(TaskId.new(), UserId.local(), "main")
    try:
        LOGGER.info("before")
        bind_step(3)
        LOGGER.info("during")
        bind_step(4)
        LOGGER.info("later")
    finally:
        unbind(token)
    assert [getattr(r, "step") for r in capture.records] == [None, 3, 4]  # noqa: B009


def test_log_2_a_step_with_no_task_bound_does_nothing(capture: LogCapture) -> None:
    bind_step(2)
    LOGGER.info("x")
    assert stamped(capture.records[0]) == (None, None, None, None)


def test_log_2_unbinding_goes_back_to_what_was_bound_before(capture: LogCapture) -> None:
    outer, inner = TaskId.new(), TaskId.new()
    first = bind_task(outer, UserId.local(), "main")
    second = bind_task(inner, UserId.local(), "sub")
    LOGGER.info("inner")
    unbind(second)
    LOGGER.info("outer")
    unbind(first)
    assert [getattr(r, "task_id") for r in capture.records] == [str(inner), str(outer)]  # noqa: B009


def test_log_2_two_tasks_running_together_never_see_each_others_context(
    capture: LogCapture,
) -> None:
    async def work(name: str, task: TaskId) -> None:
        token = bind_task(task, UserId.local(), name)
        try:
            for step in (1, 2, 3):
                bind_step(step)
                await asyncio.sleep(0.01)
                LOGGER.info("%s %s", name, step)
        finally:
            unbind(token)

    a, b = TaskId.new(), TaskId.new()

    async def both() -> None:
        await asyncio.gather(work("a", a), work("b", b))

    asyncio.run(both())
    assert len(capture.records) == 6
    for record in capture.records:
        name = record.getMessage().split()[0]
        expected = a if name == "a" else b
        assert getattr(record, "task_id") == str(expected)  # noqa: B009
        assert getattr(record, "agent") == name  # noqa: B009
        assert getattr(record, "step") == int(record.getMessage().split()[1])  # noqa: B009


def test_log_1_an_event_carries_its_name_and_its_fields_and_uses_the_level_given(
    capture: LogCapture,
) -> None:
    log_event(LOGGER, "model_call", model="m", tokens_in=3, cost=None)
    log_event(LOGGER, "tool_call", logging.WARNING, tool="shell", nested={"a": [1, 2]})
    first, second = capture.records
    assert getattr(first, "event") == "model_call"  # noqa: B009
    assert getattr(first, "data") == {"model": "m", "tokens_in": 3, "cost": None}  # noqa: B009
    assert first.levelno == logging.INFO
    assert first.getMessage() == "model_call"
    assert getattr(second, "data") == {"tool": "shell", "nested": {"a": [1, 2]}}  # noqa: B009
    assert second.levelno == logging.WARNING


def test_log_1_an_event_below_the_loggers_level_is_not_made(capture: LogCapture) -> None:
    quiet = logging.getLogger("agentos.test.quiet")
    quiet.setLevel(logging.ERROR)
    quiet.addHandler(capture)
    try:
        log_event(quiet, "model_call", model="m")
    finally:
        quiet.removeHandler(capture)
    assert capture.records == []
