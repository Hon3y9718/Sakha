"""Acceptance tests for wrong arguments to a known command (docs/PLAN.md, CLH 5)."""

from pathlib import Path

import pytest

from agentos.cli.usage import CLI_COMMANDS, USAGE
from tests.support.terminal import Terminal

# (arguments, whether the command may create the home before it notices the mistake)
CASES: list[tuple[list[str], bool]] = [
    (["run"], False),
    (["run", "one", "two"], False),
    (["tasks", "--limit", "0"], False),
    (["tasks", "--limit"], False),
    (["tasks", "--bogus"], False),
    (["audit"], False),
    (["audit", "a", "b"], False),
    (["logs", "--bogus", "x"], False),
    (["logs", "--limit", "many"], False),
    (["logs", "--level", "loud"], False),
    (["logs", "--task"], False),
    (["keys", "extra"], False),
    (["setup", "--bogus"], False),
    (["doctor", "extra"], False),
    (["serve", "extra"], False),
    (["devices"], False),
    (["devices", "add", "web"], False),
    (["devices", "add", "web", "--kind", "robot"], False),
    (["devices", "list", "extra"], False),
    (["devices", "revoke"], False),
    (["devices", "frobnicate"], False),
    (["monitor", "extra"], False),
    (["remote"], False),
    (["remote", "add"], False),
    (["remote", "run"], False),
    (["remote", "approvals", "extra"], False),
    (["orders", "frobnicate"], True),
    (["orders", "pause"], True),
    (["eval", "--bogus"], False),
    (["eval", "--runs", "99"], False),
    (["eval", "--live"], False),
    (["folders", "frobnicate"], True),
    (["folders", "add"], True),
    (["config"], False),
    (["config", "show", "extra"], False),
    (["config", "set", "only_a_name"], False),
    (["debug"], False),
    (["debug", "export", "--bogus", "x"], False),
    (["debug", "export", "--last", "0"], False),
    (["debug", "export", "--last", "1", "--task", "x"], False),
    (["help", "a", "b"], False),
]


@pytest.mark.parametrize(("argv", "may_create_home"), CASES, ids=[" ".join(c[0]) for c in CASES])
def test_clh_5_wrong_arguments_say_what_is_wrong_then_show_only_that_commands_usage(
    argv: list[str], may_create_home: bool, tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert term.out == []
    assert term.err
    assert not term.err[0].startswith("usage:")
    text = "\n".join(term.err)
    name = argv[0]
    if name in ("orders", "folders"):
        assert f"usage: {name} [" in text
    else:
        for row in (c for c in CLI_COMMANDS if c.name == name):
            assert row.usage in text
    for other in CLI_COMMANDS:
        if other.name != name:
            assert other.usage not in text
    assert USAGE not in text
    if not may_create_home:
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
