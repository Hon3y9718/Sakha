"""Acceptance tests for `agentos run` and folders (docs/PLAN.md, ACC 7)."""

import json
from pathlib import Path

from tests.support.replies import InOrder, text_reply, tool_call_reply
from tests.support.terminal import Terminal, configured

CONFIG = 'model = "openai:gpt-test"\n'
NO_DEFAULTS = "\n[access]\ndefault_reads = false\n"
NO_FOLDERS = "\n[access]\nworkspace_created = true\ndefault_reads = false\n"


def terminal(tmp_path: Path, extra: str = "") -> tuple[Terminal, Path]:
    term = configured(tmp_path, CONFIG + extra)
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "report.txt").write_text("quarterly numbers")
    term.transport = InOrder(
        tool_call_reply("read_file", path=str(downloads / "report.txt")), text_reply("Done.")
    )
    return term, downloads


def seen_by_model(term: Terminal) -> str:
    return json.dumps(term.transport.sent[1].body)  # type: ignore[attr-defined]


def test_acc_7_run_never_asks_and_refuses_a_folder_with_no_grant_naming_its_path(
    tmp_path: Path,
) -> None:
    term, downloads = terminal(tmp_path, NO_FOLDERS)
    before = (term.agentos / "config.toml").read_text()
    assert term.run("run", "read my report") == 0
    assert str(downloads) in seen_by_model(term)
    assert "/folders" in seen_by_model(term)
    assert "quarterly numbers" not in seen_by_model(term)
    assert (term.agentos / "config.toml").read_text() == before


def test_acc_7_run_uses_a_saved_grant(tmp_path: Path) -> None:
    downloads = tmp_path / "Downloads"
    grant = (
        f'\n[[grants.folder]]\npath = "{downloads}"\nmode = "read"\n'
        'given_at = 1766000000000\nchannel = "cli"\n'
    )
    term, _ = terminal(tmp_path, grant)
    assert term.run("run", "read my report") == 0
    assert "quarterly numbers" in seen_by_model(term)


def test_acc_1_with_no_folder_at_all_a_shell_call_is_refused_naming_folders(tmp_path: Path) -> None:
    term, _ = terminal(tmp_path, NO_DEFAULTS)
    term.transport = InOrder(text_reply("Done."))
    assert term.run("run", "hi") == 0
    assert term.run("folders", "remove", str(tmp_path / "AgentOS")) == 0
    term.transport = InOrder(tool_call_reply("shell", command="ls"), text_reply("Done."))
    assert term.run("run", "read my report") == 0
    assert "/folders" in seen_by_model(term)


def test_acc_4_a_hand_written_grant_to_the_home_folder_is_ignored_with_a_notice(
    tmp_path: Path,
) -> None:
    grant = (
        f'\n[[grants.folder]]\npath = "{tmp_path}"\nmode = "write"\n'
        'given_at = 1766000000000\nchannel = "cli"\n'
    )
    term, _ = terminal(tmp_path, grant + NO_DEFAULTS)
    assert term.run("run", "read my report") == 0
    assert any("ignored" in line for line in term.err)
    assert "quarterly numbers" not in seen_by_model(term)
