"""Acceptance tests for wrong arguments to a known command (docs/PLAN.md, CLH 5)."""

from pathlib import Path

import pytest

from agentos.cli.usage import CLI_COMMANDS, USAGE
from tests.support.terminal import Terminal

CASES: list[list[str]] = [
    ["run"],
    ["run", "one", "two"],
    ["tasks", "--limit", "0"],
    ["tasks", "--limit"],
    ["tasks", "--bogus"],
    ["audit"],
    ["audit", "a", "b"],
    ["logs", "--bogus", "x"],
    ["logs", "--limit", "many"],
    ["logs", "--level", "loud"],
    ["logs", "--task"],
    ["keys", "extra"],
    ["setup", "--bogus"],
    ["doctor", "extra"],
    ["serve", "extra"],
    ["devices"],
    ["devices", "add", "web"],
    ["devices", "add", "web", "--kind", "robot"],
    ["devices", "list", "extra"],
    ["devices", "revoke"],
    ["devices", "frobnicate"],
    ["monitor", "extra"],
    ["remote"],
    ["remote", "add"],
    ["remote", "run"],
    ["remote", "approvals", "extra"],
    ["orders", "frobnicate"],
    ["orders", "pause"],
    ["eval", "--bogus"],
    ["eval", "--runs", "99"],
    ["eval", "--live"],
    ["folders", "frobnicate"],
    ["folders", "add"],
    ["connectors", "frobnicate"],
    ["connectors", "enable"],
    ["connectors", "add", "x"],
    ["connectors", "add", "x", "--bad", "1"],
    ["config"],
    ["config", "show", "extra"],
    ["config", "set", "only_a_name"],
    ["debug"],
    ["debug", "export", "--bogus", "x"],
    ["debug", "export", "--last", "0"],
    ["debug", "export", "--last", "1", "--task", "x"],
    ["help", "a", "b"],
]


@pytest.mark.parametrize("argv", CASES, ids=[" ".join(c) for c in CASES])
def test_clh_5_wrong_arguments_say_what_is_wrong_then_show_only_that_commands_usage(
    argv: list[str], tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert term.out == []
    assert term.err
    assert not term.err[0].startswith("usage:")
    text = "\n".join(term.err)
    name = argv[0]
    if name in ("orders", "folders", "connectors"):
        assert f"usage: {name} [" in text
    else:
        for row in (c for c in CLI_COMMANDS if c.name == name):
            assert row.usage in text
    for other in CLI_COMMANDS:
        if other.name != name:
            assert other.usage not in text
    assert USAGE not in text
    assert not term.agentos.exists()


def test_clh_5_the_owners_case_names_the_missing_kind(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("devices", "add", "web") == 2
    assert "--kind" in term.err[0]
    assert not term.agentos.exists()


def test_clh_5_echoed_text_is_escaped(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("logs", "--bad\x1b[2Jopt\u202e", "x") == 2
    assert "bad" in term.err[0]
    assert "\x1b" not in term.printed
    assert "\u202e" not in term.printed
