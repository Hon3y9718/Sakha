"""Acceptance tests for help, version and unknown commands (docs/PLAN.md, CLH 1 to 4, 6)."""

from importlib.metadata import version
from pathlib import Path

import pytest

from agentos.cli.usage import CLI_COMMANDS, USAGE
from tests.support.terminal import Terminal

NAMES = sorted({c.name for c in CLI_COMMANDS})


@pytest.mark.parametrize("argv", [["--help"], ["-h"], ["help"]])
def test_clh_1_help_prints_the_full_list_and_touches_nothing(
    argv: list[str], tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 0
    assert term.out == [USAGE]
    assert term.err == []
    assert not term.agentos.exists()


@pytest.mark.parametrize("flag", ["--help", "-h"])
@pytest.mark.parametrize("name", NAMES)
def test_clh_2_command_help_shows_only_that_commands_rows_and_an_example(
    name: str, flag: str, tmp_path: Path
) -> None:
    term = Terminal(tmp_path)
    assert term.run(name, flag) == 0
    assert term.err == []
    assert not term.agentos.exists()
    text = "\n".join(term.out)
    rows = [c for c in CLI_COMMANDS if c.name == name]
    for row in rows:
        assert row.usage in text
        assert row.text in text
        assert row.example.startswith(f"agentos {name}")
        assert row.example in text
    for other in CLI_COMMANDS:
        if other.name != name:
            assert other.usage not in text


def test_clh_2_help_flag_after_other_words_is_not_command_help(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("tasks", "--limit", "--help") == 2
    assert term.out == []


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_clh_3_version_prints_the_installed_version(flag: str, tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run(flag) == 0
    assert term.out == [f"agentos {version('agentos')}"]
    assert term.err == []
    assert not term.agentos.exists()


def test_clh_4_close_unknown_command_suggests_it_and_shows_only_its_usage(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("devics", "list") == 2
    text = "\n".join(term.err)
    assert "devics" in text
    assert "devices" in text
    assert next(c.usage for c in CLI_COMMANDS if c.name == "devices") in text
    assert USAGE not in text
    assert term.out == []
    assert not term.agentos.exists()


def test_clh_4_far_unknown_command_names_it_and_lists_everything(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("zzzzqq") == 2
    assert "zzzzqq" in term.err[0]
    assert USAGE in "\n".join(term.err)
    assert term.out == []
    assert not term.agentos.exists()


def test_clh_4_unknown_command_is_escaped_for_the_terminal(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("bad\x1b[31m\u202ename") == 2
    text = "\n".join(term.err)
    assert "\x1b" not in text
    assert "\u202e" not in text


def test_clh_6_no_arguments_and_no_terminal_lists_everything(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    assert term.run() == 2
    assert USAGE in "\n".join(term.err)
    assert term.out == []
