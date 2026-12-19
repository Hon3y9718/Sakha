"""Mutation-driven additions for TASK 4 (docs/PLAN.md)."""

from agentos.core.time import SystemClock


def test_task_4_system_clock_returns_whole_milliseconds() -> None:
    assert isinstance(SystemClock().now().millis, int)
