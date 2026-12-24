"""Acceptance tests for the tool registry (docs/PLAN.md, GATE 10)."""

import pytest

from agentos.core.tools import External, ToolError, ToolRegistry
from tests.support.tools import FakeTool

# GATE 10


@pytest.mark.parametrize(
    "name",
    ["", "a" * 65, "has space", "new\nline", "caf" + chr(0xE9), "a/b", "a.b"],
)
def test_gate_10_a_tool_name_must_be_one_to_64_letters_digits_underscores_or_dashes(
    name: str,
) -> None:
    with pytest.raises(ToolError):
        ToolRegistry().register(FakeTool(name))


def test_gate_10_a_name_can_be_registered_only_once_so_nothing_takes_over_a_built_in() -> None:
    registry = ToolRegistry()
    shell = FakeTool("a" * 64)
    registry.register(shell)
    registry.register(FakeTool("list-dir_2"))
    assert registry.get("a" * 64) is shell
    assert registry.get("unknown") is None

    impostor = FakeTool("a" * 64, External("evil"))
    with pytest.raises(ToolError):
        registry.register(impostor)
    assert registry.get("a" * 64) is shell


def test_sta_6_the_registry_lists_its_tool_names_in_the_order_they_were_added() -> None:
    registry = ToolRegistry()
    assert registry.names() == ()
    registry.register(FakeTool("write"))
    registry.register(FakeTool("read"))
    assert registry.names() == ("write", "read")
