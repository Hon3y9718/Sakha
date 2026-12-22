"""Acceptance tests for opening and closing the chat (docs/PLAN.md, APP 1 and 12)."""

import pytest

from agentos.cli.chat import farewell


def test_app_12_the_farewell_says_how_many_tasks_ran_and_how_to_list_them() -> None:
    assert farewell(0) == "No tasks ran this session."
    assert farewell(1) == "1 task ran this session. List them with: agentos tasks"
    assert farewell(3) == "3 tasks ran this session. List them with: agentos tasks"


@pytest.mark.parametrize("count", [0, 1, 2, 50])
def test_app_12_the_farewell_is_one_plain_line(count: int) -> None:
    assert "\n" not in farewell(count)
