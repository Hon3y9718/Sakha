"""Acceptance tests for `agentos folders` (docs/PLAN.md, ACC 8, and ACC 4 and 10 through it)."""

import re
from pathlib import Path

import pytest

from agentos.cli.home import DATABASE_NAME
from agentos.cli.usage import USAGE
from agentos.core.secrets import Redactor
from agentos.store.audit import SqliteAuditLog
from tests.support.terminal import Terminal, configured


def terminal(tmp_path: Path) -> Terminal:
    term = configured(tmp_path)
    (tmp_path / "Docs").mkdir()
    return term


def audited(term: Terminal, kind: str) -> list[str]:
    log = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        return [str(e.detail["path"]) for e in log.without_task() if e.kind == kind]
    finally:
        log.close()


def test_acc_8_list_shows_config_and_saved_folders_with_mode_and_source(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "add", str(tmp_path / "Docs"), "--read") == 0
    term.out.clear()
    assert term.run("folders") == 0
    work, docs = (line for line in term.out)
    assert work.endswith("read and write  config.toml [files] allowed")
    assert str((tmp_path / "work").resolve()) in work
    assert docs.endswith("read only  saved")
    assert str((tmp_path / "Docs").resolve()) in docs


def test_acc_8_add_is_read_and_write_by_default_and_audited(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "add", str(tmp_path / "Docs")) == 0
    assert "read and write" in term.printed
    term.out.clear()
    term.run("folders")
    assert any(line.endswith("read and write  saved") for line in term.out)
    assert audited(term, "grant_added") == [str((tmp_path / "Docs").resolve())]
    assert "read and write" in USAGE


def test_acc_8_remove_deletes_the_saved_grant_and_audits_it(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    term.run("folders", "add", str(tmp_path / "Docs"))
    assert term.run("folders", "remove", str(tmp_path / "Docs")) == 0
    assert "[[grants" not in (term.agentos / "config.toml").read_text()
    term.out.clear()
    term.run("folders")
    assert not any("saved" in line for line in term.out)
    assert audited(term, "grant_removed") == [str((tmp_path / "Docs").resolve())]


def test_acc_8_a_folder_from_config_cannot_be_removed_here(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "remove", str(tmp_path / "work")) == 2
    assert "config.toml" in "\n".join(term.err)
    assert "[files]" in (term.agentos / "config.toml").read_text()


def test_acc_8_removing_a_folder_that_is_not_allowed_is_an_error(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "remove", str(tmp_path / "Docs")) == 2
    assert "not an allowed folder" in "\n".join(term.err)


@pytest.mark.parametrize("spelling", ["~", ".", "work/..", "/", "~/.ssh", "~/Library"])
def test_acc_4_a_refused_place_is_refused_with_the_reason_however_it_is_spelled(
    tmp_path: Path, spelling: str
) -> None:
    term = terminal(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / "Library").mkdir()
    before = (term.agentos / "config.toml").read_text()
    assert term.run("folders", "add", spelling) == 2
    assert "cannot be granted" in "\n".join(term.err)
    assert (term.agentos / "config.toml").read_text() == before
    assert len(audited(term, "grant_refused")) == 1


@pytest.mark.parametrize(
    "words",
    [
        ("add",),
        ("add", "a", "b"),
        ("add", "--read"),
        ("add", "Docs", "--read", "--read"),
        ("remove",),
        ("nope",),
    ],
)
def test_acc_8_a_bad_argument_prints_the_usage_and_exits_2(
    tmp_path: Path, words: tuple[str, ...]
) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", *words) == 2
    assert "usage: folders" in "\n".join(term.err)


def test_acc_8_a_path_that_is_not_a_folder_exits_2(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "add", str(tmp_path / "missing")) == 2
    assert "is not a folder" in "\n".join(term.err)


def test_acc_10_control_characters_in_a_folder_name_are_escaped_in_the_list(
    tmp_path: Path,
) -> None:
    term = terminal(tmp_path)
    (tmp_path / "evil\x1b[31m").mkdir()
    assert term.run("folders", "add", str(tmp_path / "evil\x1b[31m")) == 0
    term.run("folders")
    assert "\x1b" not in term.printed


def test_acd_8_list_says_where_each_saved_folder_came_from(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    (tmp_path / "Documents").mkdir()
    assert term.run("run", "hello") == 0  # a first start makes the workspace and the defaults
    assert term.run("folders", "add", str(tmp_path / "Docs"), "--read") == 0
    term.out.clear()
    assert term.run("folders") == 0
    by_path = {line: line for line in term.out}
    workspace = next(line for line in by_path if str(tmp_path.resolve() / "AgentOS") in line)
    default = next(line for line in by_path if str(tmp_path.resolve() / "Documents") in line)
    yours = next(line for line in by_path if str(tmp_path.resolve() / "Docs") in line)
    assert workspace.startswith("workspace  ")
    assert default.startswith("default  ")
    assert re.match(r"you \d{4}-\d{2}-\d{2}  ", yours)
    assert yours.endswith("read only  saved")
