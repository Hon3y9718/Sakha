"""Acceptance tests for `agentos config diff` and `agentos config reset` (PLAN SET 9)."""

from pathlib import Path

from agentos.cli.usage import command_usage
from agentos.core.audit import Actor
from agentos.core.models import Provider
from agentos.core.secrets import Redactor
from agentos.core.settings import default_config_text
from agentos.store.audit import SqliteAuditLog
from tests.support.terminal import Terminal, configured


def file_text(term: Terminal) -> str:
    return (term.agentos / "config.toml").read_text()


def with_default_file(tmp_path: Path) -> Terminal:
    return configured(tmp_path, default_config_text(Provider.OPENAI))


def kinds(term: Terminal) -> list[tuple[str, str, Actor]]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return [(e.kind, e.outcome, e.actor) for e in log.without_task()]
    finally:
        log.close()


def test_set_9_diff_prints_nothing_on_the_default_file_and_exits_0(tmp_path: Path) -> None:
    term = with_default_file(tmp_path)
    assert term.run("config", "diff") == 0
    assert term.out == []
    assert term.err == []


def test_set_9_diff_lists_a_changed_value_with_its_default(tmp_path: Path) -> None:
    term = with_default_file(tmp_path)
    assert term.run("config", "set", "max_steps", "7") == 0
    term.out.clear()
    assert term.run("config", "diff") == 0
    assert term.out == ["max_steps = 7  (default 20)"]


def test_set_9_diff_with_no_file_prints_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("config", "diff") == 0
    assert term.out == []


def test_set_9_reset_asks_then_puts_the_setting_back_and_audits_it(tmp_path: Path) -> None:
    term = with_default_file(tmp_path)
    term.run("config", "set", "max_steps", "7")
    term.answers = ["y"]
    assert term.run("config", "reset", "max_steps") == 0
    term.out.clear()
    assert term.run("config", "diff") == 0
    assert term.out == []
    assert ("config_changed", "ok", Actor("user", "cli")) in kinds(term)
    assert kinds(term).count(("config_changed", "ok", Actor("user", "cli"))) == 2


def test_set_9_reset_answered_no_changes_nothing(tmp_path: Path) -> None:
    term = with_default_file(tmp_path)
    term.run("config", "set", "max_steps", "7")
    before = file_text(term)
    term.answers = ["n"]
    assert term.run("config", "reset", "max_steps") == 1
    assert file_text(term) == before


def test_set_9_reset_without_a_terminal_is_refused_and_changes_nothing(tmp_path: Path) -> None:
    term = with_default_file(tmp_path)
    term.run("config", "set", "max_steps", "7")
    before = file_text(term)
    term.interactive = False
    assert term.run("config", "reset", "max_steps") == 2
    assert "terminal" in "\n".join(term.err)
    assert file_text(term) == before


def test_set_9_reset_refuses_keys_and_widening_settings_and_says_how_to_change_them(
    tmp_path: Path,
) -> None:
    term = with_default_file(tmp_path)
    before = file_text(term)
    for name in ("secrets", "files.allowed", "shell.trusted", "connectors"):
        term.err.clear()
        term.answers = ["y"]
        assert term.run("config", "reset", name) == 2
        assert "cannot be changed here" in "\n".join(term.err)
    assert file_text(term) == before


def test_set_9_reset_of_an_unknown_name_or_wrong_arguments_is_a_one_line_usage_error(
    tmp_path: Path,
) -> None:
    term = with_default_file(tmp_path)
    assert term.run("config", "reset", "nonsense") == 2
    assert term.err[-1] == command_usage("config")
    term.err.clear()
    assert term.run("config", "reset") == 2
    assert term.err[0] == "config reset takes one NAME"
    term.err.clear()
    assert term.run("config", "diff", "x") == 2
    assert term.err[0] == "config diff takes no arguments"


def test_set_9_diff_and_reset_are_in_the_usage_and_match_in_any_casing(tmp_path: Path) -> None:
    assert "config diff" in command_usage("config")
    assert "config reset" in command_usage("config")
    term = with_default_file(tmp_path)
    assert term.run("CONFIG", "DIFF") == 0
