"""Acceptance tests for `agentos folders` (docs/PLAN.md, ACC 8, and ACC 4 and 10 through it)."""

import asyncio
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest
from textual.app import App

from agentos.cli.foldergrants import (
    FOLDERS_USAGE,
    FolderAccess,
    FolderCommand,
    TerminalGrantAsker,
    never_trusted,
    suggested_places,
    usage_reason,
)
from agentos.cli.grantscreen import CANCEL, NO
from agentos.cli.home import DATABASE_NAME
from agentos.cli.usage import USAGE
from agentos.core.approval import GrantAnswer, GrantRequest
from agentos.core.audit import AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.grants import GrantStore
from agentos.tools.folders import AllowedFolders
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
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


@dataclass
class World:
    """A user home, an AgentOS home, a grant store with an audit list, and the running folders."""

    user_home: Path
    home: Path
    audit: ListAuditLog
    clock: FixedClock
    store: GrantStore
    live: AllowedFolders

    def folder(self, name: str) -> str:
        path = self.user_home / name
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def kinds(self, kind: str) -> list[AuditEvent]:
        return [e for e in self.audit.events if e.kind == kind]

    def command(self, configured: Sequence[str] = ()) -> FolderCommand:
        return FolderCommand(
            self.store,
            home=self.home,
            user_home=self.user_home,
            cwd=self.user_home,
            configured=configured,
            live=self.live,
        )


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    user_home = tmp_path.resolve() / "me"
    home = user_home / ".agentos"
    home.mkdir(parents=True)
    audit, clock = ListAuditLog(), FixedClock(Timestamp(1_766_000_000_000))
    store = GrantStore(home, user_home=user_home, user=UserId.local(), clock=clock, audit=audit)
    live = AllowedFolders([], user_home, home)
    yield World(user_home, home, audit, clock, store, live)
    live.close()


def saved_paths(w: World) -> dict[str, str]:
    return {g.path: g.mode for g in w.store.load()[0]}


def test_fold_1_a_grant_is_saved_or_held_with_its_mode_and_a_refused_one_says_why(
    world: World,
) -> None:
    access = FolderAccess(world.store, world.live)
    saved, held = world.folder("a"), world.folder("b")
    assert access.grant(saved, "write", save=True) is None
    assert access.grant(held, "read", save=False) is None
    assert saved_paths(world) == {saved: "write"}
    assert (access.mode_of(saved), access.mode_of(held)) == ("write", "read")
    (hold,) = (e for e in world.kinds("grant_added") if e.detail.get("saved") is False)
    assert (hold.detail["path"], hold.detail["mode"]) == (held, "read")
    why = access.grant(str(world.user_home), "read", save=False)
    assert why is not None
    assert "home folder" in why
    assert access.mode_of(str(world.user_home)) is None


def test_fold_2_a_no_is_audited_with_the_mode_and_grants_nothing(world: World) -> None:
    access = FolderAccess(world.store, world.live)
    path = world.folder("a")
    access.deny(path, "write")
    (event,) = world.kinds("grant_refused")
    assert (event.detail["path"], event.detail["mode"]) == (path, "write")
    assert access.mode_of(path) is None


def test_fold_3_restore_puts_a_folder_back_to_how_far_it_was_allowed(world: World) -> None:
    access = FolderAccess(world.store, world.live)
    path = world.folder("a")
    access.grant(path, "write", save=False)
    access.restore(path, "read")
    assert (access.mode_of(path), world.live.paths) == ("read", (path,))
    access.restore(path, "write")
    assert access.mode_of(path) == "write"
    access.restore(path, None)
    assert (access.mode_of(path), world.live.paths) == (None, ())


def test_fold_4_a_folder_is_covered_by_itself_and_what_is_inside_but_not_by_a_lookalike(
    world: World,
) -> None:
    access = FolderAccess(world.store, world.live)
    path = world.folder("proj")
    access.grant(path, "read", save=False)
    assert access.covers(path)
    assert access.covers(path + "/sub/deeper")
    assert not access.covers(path + "2")
    assert not access.covers(str(world.user_home))


@pytest.mark.parametrize("folder", [".ssh", "Library", ".agentos"])
def test_fold_5_never_trusted_refuses_places_below_the_home_folder(
    world: World, folder: str
) -> None:
    refused = never_trusted(
        str(world.user_home / folder), user_home=world.user_home, agentos_home=world.home
    )
    assert refused is not None
    ok = never_trusted(
        str(world.user_home / "Projects"), user_home=world.user_home, agentos_home=world.home
    )
    assert ok is None


class FakeApp:
    """Stands in for the running chat: answers each dialog with the next scripted choice."""

    def __init__(self, *choices: str) -> None:
        self.is_running = True
        self.screen: object = None
        self.asked: list[object] = []
        self.notices: list[tuple[str, str]] = []
        self._choices = list(choices)

    def push_screen(self, screen: object, done: Callable[[str | None], None]) -> None:
        self.asked.append(screen)
        done(self._choices.pop(0))

    def pop_screen(self) -> None:
        pass

    def notify(self, message: str, severity: str = "information") -> None:
        self.notices.append((message, severity))


def asker(world: World, *choices: str) -> tuple[TerminalGrantAsker, FakeApp, FolderAccess]:
    app = FakeApp(*choices)
    access = FolderAccess(world.store, world.live)
    return TerminalGrantAsker(cast(App[None], app), access), app, access


def request(path: str, *, write: bool) -> GrantRequest:
    return GrantRequest(TaskId.new(), UserId.local(), path, write)


@pytest.mark.parametrize("write", [False, True])
def test_fold_6_each_answer_maps_to_its_result_mode_and_saving(world: World, write: bool) -> None:
    needed = "write" if write else "read"
    table = [
        ("read", GrantAnswer.READ_ONLY, "read", True),
        ("write", GrantAnswer.READ_WRITE, "write", True),
        ("once", GrantAnswer.ONCE, needed, False),
    ]
    for number, (choice, answer, mode, saved) in enumerate(table):
        path = world.folder(f"f{number}")
        ask, _, access = asker(world, choice)
        assert asyncio.run(ask.ask(request(path, write=write))) is answer
        assert access.mode_of(path) == mode
        assert (path in saved_paths(world)) is saved
        assert saved_paths(world).get(path, mode) == mode


@pytest.mark.parametrize("write", [False, True])
def test_fold_7_a_no_is_audited_for_the_mode_the_call_needed_and_cancel_does_nothing(
    world: World, write: bool
) -> None:
    path = world.folder("a")
    ask, _, access = asker(world, NO, CANCEL)
    assert asyncio.run(ask.ask(request(path, write=write))) is GrantAnswer.NO
    (event,) = world.kinds("grant_refused")
    assert event.detail["mode"] == ("write" if write else "read")
    assert asyncio.run(ask.ask(request(path, write=write))) is GrantAnswer.CANCELLED
    assert len(world.kinds("grant_refused")) == 1
    assert access.mode_of(path) is None


def test_fold_8_with_nobody_to_ask_the_answer_is_no(world: World) -> None:
    ask, app, _ = asker(world)
    app.is_running = False
    assert asyncio.run(ask.ask(request(world.folder("a"), write=False))) is GrantAnswer.NO
    assert app.asked == []


def test_fold_9_a_folder_that_cannot_be_granted_is_said_as_an_error_and_answered_no(
    world: World,
) -> None:
    ask, app, access = asker(world, "write")
    home = str(world.user_home)
    assert asyncio.run(ask.ask(request(home, write=True))) is GrantAnswer.NO
    ((message, severity),) = app.notices
    assert severity == "error"
    assert "home folder" in message
    assert access.mode_of(home) is None


def test_fold_10_a_one_call_grant_is_taken_back_to_how_far_the_folder_was_before(
    world: World,
) -> None:
    widened, fresh = world.folder("widened"), world.folder("fresh")
    ask, _, access = asker(world, "once", "once")
    access.grant(widened, "read", save=True)
    first, second = request(widened, write=True), request(fresh, write=False)
    assert asyncio.run(ask.ask(first)) is GrantAnswer.ONCE
    assert access.mode_of(widened) == "write"
    assert asyncio.run(ask.ask(second)) is GrantAnswer.ONCE
    ask.release(first)
    assert access.mode_of(widened) == "read"
    assert access.mode_of(fresh) == "read"
    ask.release(second)
    assert access.mode_of(fresh) is None
    ask.release(second)  # a second release changes nothing
    assert access.mode_of(widened) == "read"


@pytest.mark.parametrize(
    ("words", "reason"),
    [
        ([], None),
        (["reset"], None),
        (["remove", "a"], None),
        (["add", "a"], None),
        (["add", "a", "--read"], None),
        (["add"], "folders add needs PATH (and --read, if given, after it)"),
        (["add", "a", "b"], "folders add needs PATH (and --read, if given, after it)"),
        (["remove"], "folders remove needs one PATH"),
        (["remove", "a", "b"], "folders remove needs one PATH"),
        (["reset", "a"], "folders reset takes nothing after it"),
        (["nope", "a"], "unknown action for folders: nope"),
    ],
)
def test_fold_11_each_wrong_folders_command_says_what_is_wrong(
    words: list[str], reason: str | None
) -> None:
    assert usage_reason(words) == reason


def test_fold_12_the_command_does_what_it_is_told_and_a_wrong_one_fails_with_the_usage(
    world: World,
) -> None:
    assert world.command().run(["nope"]) == (False, [FOLDERS_USAGE])
    assert world.command().run(["add"]) == (False, [FOLDERS_USAGE])
    assert world.command().run(["remove", "a", "b"]) == (False, [FOLDERS_USAGE])


def test_fold_13_a_saved_folder_shows_who_allowed_it_and_the_day_in_utc(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Asia/Kolkata")  # already the next day there
    time.tzset()
    try:
        world.clock.set(Timestamp(1_766_000_000_000))  # 2025-12-17 19:33 UTC, 2025-12-18 in India
        path = world.folder("a")
        world.store.add(Path(path), "read", "cli")
        (line,) = world.command().lines()
        assert line == f"you 2025-12-17  {path}  read only  saved"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_fold_14_the_list_shows_every_source_once_with_the_right_mode(world: World) -> None:
    configured_dir, saved_dir = world.folder("conf"), world.folder("saved")
    session_write, session_read = world.folder("sw"), world.folder("sr")
    world.store.add(Path(saved_dir), "write", "cli")
    for path, mode in [
        (configured_dir, "write"),
        (saved_dir, "write"),
        (session_write, "write"),
        (session_read, "read"),
    ]:
        world.live.add(Path(path), mode)  # type: ignore[arg-type]
    lines = world.command([configured_dir]).lines()
    paths = (configured_dir, saved_dir, session_write, session_read)
    by_path = {path: line for line in lines for path in paths if path in line}
    assert len(lines) == 4
    assert by_path[configured_dir] == (
        f"{configured_dir}  read and write  config.toml [files] allowed"
    )
    assert by_path[saved_dir].startswith("you ")
    assert by_path[saved_dir].endswith("read and write  saved")
    assert by_path[session_write] == f"{session_write}  read and write  this session only"
    assert by_path[session_read] == f"{session_read}  read only  this session only"


def test_fold_15_adding_says_it_is_allowed_and_a_configured_folder_is_no_error(
    world: World,
) -> None:
    configured_dir, other = world.folder("conf"), world.folder("other")
    ok, lines = world.command([configured_dir]).add(Path(configured_dir), "write")
    assert ok
    assert configured_dir in lines[0]
    assert saved_paths(world) == {}
    for mode in ("read", "write"):
        assert world.command().add(Path(other), mode)[0]  # type: ignore[arg-type]
        assert (other in world.live.write_paths) is (mode == "write")
        assert other in world.live.paths


def test_fold_16_removing_a_session_only_folder_audits_the_mode_it_had(world: World) -> None:
    command = world.command()
    for name, mode in [("w", "write"), ("r", "read")]:
        path = world.folder(name)
        world.live.add(Path(path), mode)  # type: ignore[arg-type]
        assert command.remove(Path(path)) == (True, [f"Removed {path}."])
        assert path not in world.live.paths
    released = world.kinds("grant_removed")
    assert [(e.detail["mode"], e.detail["saved"]) for e in released] == [
        ("write", False),
        ("read", False),
    ]
    assert command.remove(Path(world.folder("never"))) == (
        False,
        [f"{world.folder('never')} is not an allowed folder."],
    )


def test_fold_17_removing_a_saved_folder_is_audited_once_and_stops_it_at_once(
    world: World,
) -> None:
    path = world.folder("a")
    world.command().add(Path(path), "write")
    assert world.command().remove(Path(path)) == (True, [f"Removed {path}."])
    assert path not in world.live.paths
    (event,) = world.kinds("grant_removed")
    assert event.detail.get("saved") is not False


def test_fold_18_a_configured_folder_is_not_removed_here_and_stays_allowed(
    world: World,
) -> None:
    configured_dir = world.folder("conf")
    world.live.add(Path(configured_dir), "write")
    ok, lines = world.command([configured_dir]).remove(Path(configured_dir))
    assert not ok
    assert configured_dir in lines[0]
    assert configured_dir in world.live.paths


def test_fold_19_reset_grants_read_on_missing_defaults_in_this_chat_and_says_when_none_is(
    world: World,
) -> None:
    desktop = world.folder("Desktop")
    ok, lines = world.command().reset()
    assert ok
    assert lines == [f"Allowed {desktop} (read only, default)."]
    assert desktop in world.live.paths
    assert desktop not in world.live.write_paths
    ok, lines = world.command().reset()
    assert (ok, len(lines), desktop in saved_paths(world)) == (True, 1, True)
    assert "Allowed" not in lines[0]
    assert world.command().reset() == (True, lines)


def test_fold_20_reset_that_cannot_write_the_config_fails_with_the_problems(world: World) -> None:
    (world.home / "config.toml").write_text("[[[ not toml")
    ok, lines = world.command().reset()
    assert not ok
    assert lines


def test_fold_21_the_places_offered_are_the_ones_not_yet_allowed_and_this_folder(
    world: World, tmp_path: Path
) -> None:
    for name in ("Desktop", "Documents", "Downloads"):
        world.folder(name)
    cwd = tmp_path.resolve() / "elsewhere"
    cwd.mkdir()
    access = FolderAccess(world.store, world.live)
    kwargs = {"cwd": cwd, "user_home": world.user_home, "agentos_home": world.home}
    assert suggested_places(access, **kwargs) == [
        ("Desktop", str(world.user_home / "Desktop")),
        ("Documents", str(world.user_home / "Documents")),
        ("Downloads", str(world.user_home / "Downloads")),
        ("This folder", str(cwd)),
    ]
    access.grant(str(world.user_home / "Documents"), "read", save=False)
    labels = [label for label, _ in suggested_places(access, **kwargs)]
    assert labels == ["Desktop", "Downloads", "This folder"]
