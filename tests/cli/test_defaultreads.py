"""Acceptance tests for the default read folders (docs/PLAN.md, ACD 4, 5 and 12)."""

import asyncio
import json
import tomllib
from pathlib import Path
from typing import Any, cast

from agentos.cli.home import DATABASE_NAME
from agentos.core.secrets import Redactor
from agentos.store.audit import SqliteAuditLog
from tests.cli.test_runtime import config_for
from tests.cli.test_runtime import start as start_runtime
from tests.support.replies import InOrder, text_reply, tool_call_reply
from tests.support.terminal import Terminal, configured

CONFIG = 'model = "openai:gpt-test"\n'
NAMES = ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music", "Public")


def terminal(tmp_path: Path, *replies: str, config: str = CONFIG, make: tuple[str, ...] = NAMES):
    for name in make:
        (tmp_path / name).mkdir(exist_ok=True)
    term = configured(tmp_path, config)
    term.transport = InOrder(*replies, text_reply("Done."))
    return term


def start(term: Terminal) -> None:
    assert term.run("run", "hello") == 0


def file_data(term: Terminal) -> dict[str, object]:
    return tomllib.loads((term.agentos / "config.toml").read_text())


def grants(term: Terminal, channel: str) -> list[dict[str, object]]:
    table = cast("dict[str, Any]", file_data(term).get("grants", {}))
    return [
        g
        for g in cast("list[dict[str, object]]", table.get("folder", []))
        if g["channel"] == channel
    ]


def granted(term: Terminal, channel: str = "default") -> set[str]:
    return {Path(str(g["path"])).name for g in grants(term, channel)}


def test_acd_4_the_first_start_grants_read_on_the_folders_that_exist_and_creates_none(
    tmp_path: Path,
) -> None:
    term = terminal(tmp_path, make=("Desktop", "Downloads", "Music"))
    start(term)
    assert granted(term) == {"Desktop", "Downloads", "Music"}
    assert {g["mode"] for g in grants(term, "default")} == {"read"}
    assert not (tmp_path / "Documents").exists()
    assert not (tmp_path / "Public").exists()
    assert term.answers == []


def test_acd_4_every_default_folder_is_offered(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    assert granted(term) == set(NAMES)


def test_acd_4_default_reads_false_writes_none(tmp_path: Path) -> None:
    term = terminal(tmp_path, config=CONFIG + "[access]\ndefault_reads = false\n")
    start(term)
    assert grants(term, "default") == []
    assert len(grants(term, "workspace")) == 1


def test_acd_4_a_default_the_user_removed_stays_removed(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    assert term.run("folders", "remove", str(tmp_path / "Downloads")) == 0
    start(term)
    assert granted(term) == set(NAMES) - {"Downloads"}
    assert file_data(term)["access"]["defaults_applied"] is True  # type: ignore[index]


def test_acd_4_a_folder_made_after_the_first_start_is_not_granted(tmp_path: Path) -> None:
    term = terminal(tmp_path, make=("Desktop",))
    start(term)
    (tmp_path / "Music").mkdir()
    start(term)
    assert granted(term) == {"Desktop"}


def test_acd_4_the_markers_cannot_be_set_with_config_set(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    for key in ("access.defaults_applied", "access.default_reads"):
        assert term.run("config", "set", key, "false") != 0
    assert "defaults_applied = false" not in (term.agentos / "config.toml").read_text()


def test_acd_4_the_first_start_says_once_which_folders_are_read_and_how_to_remove_them(
    tmp_path: Path,
) -> None:
    term = terminal(tmp_path, make=("Desktop", "Downloads"))
    start(term)
    (line,) = [line for line in term.err if "default" in line.lower()]
    assert str((tmp_path / "Desktop").resolve()) in line
    assert str((tmp_path / "Downloads").resolve()) in line
    assert "agentos folders remove PATH" in line
    term.err.clear()
    start(term)
    assert not [line for line in term.err if "default" in line.lower()]


def test_acd_4_a_folder_the_user_already_granted_is_not_changed(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "add", str(tmp_path / "Desktop")) == 0
    start(term)
    (desktop,) = [g for g in grants(term, "cli") if Path(str(g["path"])).name == "Desktop"]
    assert desktop["mode"] == "write"
    assert "Desktop" not in granted(term)


def test_acd_5_a_default_folder_is_read_and_listed(tmp_path: Path) -> None:
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Desktop" / "todo.txt").write_text("buy milk")
    term = terminal(
        tmp_path,
        tool_call_reply("list_dir", path=str(tmp_path / "Desktop")),
        tool_call_reply("read_file", path=str(tmp_path / "Desktop" / "todo.txt")),
    )
    start(term)
    bodies = [json.dumps(sent.body) for sent in term.transport.sent]  # type: ignore[attr-defined]
    assert "todo.txt" in bodies[1]
    assert "buy milk" in bodies[2]


def test_acd_5_a_default_folder_is_never_written_edited_or_deleted(tmp_path: Path) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    (desktop / "old.txt").write_text("keep")
    term = terminal(
        tmp_path,
        tool_call_reply("write_file", path=str(desktop / "new.txt"), content="x"),
        tool_call_reply("edit_file", path=str(desktop / "old.txt"), old="keep", new="gone"),
        tool_call_reply("delete_file", path=str(desktop / "old.txt")),
    )
    start(term)
    assert not (desktop / "new.txt").exists()
    assert (desktop / "old.txt").read_text() == "keep"


def test_acd_5_a_default_folder_is_not_a_write_place_for_the_shell(tmp_path: Path) -> None:
    (tmp_path / "Desktop").mkdir()

    async def go() -> tuple[set[str], set[str]]:
        runtime = await start_runtime(config_for("openai:gpt-test"), tmp_path)
        try:
            return set(runtime.folders.paths), set(runtime.folders.write_paths)
        finally:
            runtime.close()

    readable, writable = asyncio.run(go())
    assert str((tmp_path / "Desktop").resolve()) in readable
    assert str((tmp_path / "Desktop").resolve()) not in writable


def test_acd_5_the_deny_list_hides_a_secret_on_the_desktop_and_in_downloads(
    tmp_path: Path,
) -> None:
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Desktop" / ".env").write_text("TOKEN=hunter2hunter2")
    (tmp_path / "Downloads" / ".ssh").mkdir(parents=True)
    (tmp_path / "Downloads" / ".ssh" / "id_rsa").write_text("PRIVATEKEYTEXT")
    term = terminal(
        tmp_path,
        tool_call_reply("read_file", path=str(tmp_path / "Desktop" / ".env")),
        tool_call_reply("read_file", path=str(tmp_path / "Downloads" / ".ssh" / "id_rsa")),
        tool_call_reply("search", pattern="hunter2|PRIVATEKEY", path=str(tmp_path)),
    )
    start(term)
    bodies = " ".join(json.dumps(sent.body) for sent in term.transport.sent[1:])  # type: ignore[attr-defined]
    assert "hunter2hunter2" not in bodies
    assert "PRIVATEKEYTEXT" not in bodies


def test_acd_12_every_default_grant_is_audited_without_file_content(tmp_path: Path) -> None:
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Desktop" / "secret.txt").write_text("FILECONTENT")
    term = terminal(tmp_path, make=("Desktop", "Downloads"))
    start(term)
    log = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        events = [
            e
            for e in log.without_task()
            if e.kind == "grant_added" and e.detail.get("channel") == "default"
        ]
    finally:
        log.close()
    assert {str(e.detail["path"]) for e in events} == {
        str((tmp_path / "Desktop").resolve()),
        str((tmp_path / "Downloads").resolve()),
    }
    assert {str(e.detail["mode"]) for e in events} == {"read"}
    assert {e.actor.kind for e in events} == {"user"}
    assert all(e.at is not None for e in events)
    assert "FILECONTENT" not in json.dumps([e.detail for e in events])


def test_acd_4_reset_offers_a_removed_default_again_and_leaves_other_grants_alone(
    tmp_path: Path,
) -> None:
    term = terminal(tmp_path)
    start(term)
    assert term.run("folders", "remove", str(tmp_path / "Downloads")) == 0
    assert term.run("folders", "remove", str(tmp_path / "Music")) == 0
    assert term.run("folders", "add", str(tmp_path / "Music"), "--read") == 0
    (tmp_path / "Public").rmdir()
    assert term.run("folders", "reset") == 0
    assert granted(term) == set(NAMES) - {"Public", "Music"}
    assert granted(term, "cli") == {"Music"}
    assert len(grants(term, "workspace")) == 1
    assert file_data(term)["access"]["defaults_applied"] is True  # type: ignore[index]
    assert "Downloads" in term.printed


def test_acd_4_reset_never_widens_a_grant_the_user_made(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    assert term.run("folders", "add", str(tmp_path / "Desktop")) == 0
    assert term.run("folders", "reset") == 0
    desktop = [g for g in grants(term, "cli") if Path(str(g["path"])).name == "Desktop"]
    assert [g["mode"] for g in desktop] == ["write"]


def test_acd_4_reset_keeps_to_default_reads_false(tmp_path: Path) -> None:
    term = terminal(tmp_path, config=CONFIG + "[access]\ndefault_reads = false\n")
    start(term)
    assert term.run("folders", "reset") == 0
    assert grants(term, "default") == []


def test_acd_4_reset_audits_each_grant_it_writes(tmp_path: Path) -> None:
    term = terminal(tmp_path, make=("Desktop",))
    start(term)
    assert term.run("folders", "remove", str(tmp_path / "Desktop")) == 0
    assert term.run("folders", "reset") == 0
    log = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        added = [
            e
            for e in log.without_task()
            if e.kind == "grant_added" and e.detail.get("channel") == "default"
        ]
    finally:
        log.close()
    assert len(added) == 2


def test_acd_8_folders_usage_and_help_list_reset(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    assert term.run("folders", "bogus") == 2
    assert "reset" in term.printed
    term.out.clear()
    term.err.clear()
    assert term.run("folders", "reset", "extra") == 2


def test_acd_7_no_chat_tool_can_reset_or_change_the_folders(tmp_path: Path) -> None:
    async def go() -> tuple[str, ...]:
        runtime = await start_runtime(config_for("openai:gpt-test"), tmp_path)
        try:
            return runtime.tool_names
        finally:
            runtime.close()

    names = asyncio.run(go())
    assert not [name for name in names if "reset" in name or name.startswith("folders")]


def user_dirs(tmp_path: Path, *lines: str) -> None:
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "user-dirs.dirs").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_acd_4_on_linux_the_folders_named_in_user_dirs_are_the_ones_granted(
    tmp_path: Path,
) -> None:
    user_dirs(
        tmp_path,
        'XDG_DOWNLOAD_DIR="$HOME/Transfers"',
        'XDG_DOCUMENTS_DIR="$HOME/Papers"',
        'XDG_MUSIC_DIR="$HOME/B\u00fccher"',
        'XDG_DESKTOP_DIR="$HOME/Downloads/../Other"',
        "# a comment and a line that is not a folder",
    )
    term = terminal(
        tmp_path,
        make=(
            "Transfers",
            "Papers",
            "B\u00fccher",
            "Downloads",
            "Documents",
            "Desktop",
            "Pictures",
            "Other",
        ),
    )
    start(term)
    assert granted(term) == {"Transfers", "Papers", "B\u00fccher", "Pictures"}


def test_acd_4_a_default_folder_the_rules_refuse_does_not_stop_the_ones_after_it(
    tmp_path: Path,
) -> None:
    user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/.ssh"')
    term = terminal(tmp_path, make=(".ssh", "Documents", "Downloads"))
    start(term)
    assert granted(term) == {"Documents", "Downloads"}


def test_acd_4_a_default_folder_that_resolves_to_a_credential_place_is_not_granted(
    tmp_path: Path,
) -> None:
    user_dirs(
        tmp_path,
        'XDG_DESKTOP_DIR="$HOME/.docker"',
        'XDG_DOCUMENTS_DIR="$HOME/.config/gh"',
        'XDG_PICTURES_DIR="$HOME/.password-store"',
        'XDG_MUSIC_DIR="$HOME/.local/share/keyrings"',
    )
    make = (".docker", ".config/gh", ".password-store", ".local/share/keyrings", "Downloads")
    for name in make:
        (tmp_path / name).mkdir(parents=True)
    term = terminal(tmp_path, make=())
    start(term)
    assert granted(term) == {"Downloads"}


def test_acd_4_reset_says_when_default_reads_are_turned_off_in_config(tmp_path: Path) -> None:
    term = terminal(tmp_path, config=CONFIG + "[access]\ndefault_reads = false\n")
    start(term)
    assert term.run("folders", "reset") == 0
    assert "default_reads" in term.printed
    assert "already allowed" not in term.printed
