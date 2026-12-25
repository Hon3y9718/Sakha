"""Acceptance tests for the about_agentos tool (docs/PLAN.md, ACC 12)."""

import asyncio

import pytest

from agentos.core.tools import Safe, ToolError
from agentos.tools.about import AboutTool


def test_acc_12_the_tool_is_always_safe_and_returns_what_the_catalogue_says() -> None:
    tool = AboutTool(lambda topic: f"about {topic}")
    assert tool.assess({"topic": "wizards"}) == Safe()
    assert asyncio.run(tool.run({"topic": "wizards"})).for_model == "about wizards"


def test_acc_12_a_topic_that_is_not_text_is_refused() -> None:
    with pytest.raises(ToolError):
        asyncio.run(AboutTool(lambda topic: topic).run({"topic": 3}))
