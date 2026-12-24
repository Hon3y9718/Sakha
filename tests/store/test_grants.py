"""Acceptance tests for the grant file (docs/PLAN.md, ACC 4, 6 and 10)."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import pytest

from agentos.core.audit import Actor, AuditEvent
from agentos.core.config import parse_config
from agentos.core.ids import UserId
from agentos.core.time import Timestamp
from agentos.store.grants import GrantError, GrantStore
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000


@dataclass
class World:
    base: Path
    home: Path  # the user's home folder
    agentos: Path
    audit: ListAuditLog
    store: GrantStore

    @property
    def file(self) -> Path:
        return self.agentos / "config.toml"

    def events(self) -> list[AuditEvent]:
        return self.audit.events

    def folder(self, name: str) -> Path:
        folder = self.home / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    home, agentos = base / "home", base / "home" / ".agentos"
    agentos.mkdir(parents=True)
    audit = ListAuditLog()
    store = GrantStore(
        agentos, user_home=home, user=UserId.local(), clock=FixedClock(Timestamp(T0)), audit=audit
    )
    return World(base, home, agentos, audit, store)


def test_acc_4_a_grant_is_saved_private_and_read_back_with_when_and_where(world: World) -> None:
    desktop = world.folder("Desktop")
    grant = world.store.add(desktop, "read", "cli")
    assert (grant.path, grant.mode, grant.given_at, grant.channel) == (
        str(desktop),
        "read",
        Timestamp(T0),
        "cli",
    )
    assert world.store.load() == ([grant], [])
    assert stat.S_IMODE(world.file.stat().st_mode) == 0o600


def test_acc_4_the_file_stays_private_when_it_replaces_a_looser_one(world: World) -> None:
    world.file.write_text("")
    world.file.chmod(0o644)
    world.store.add(world.folder("Desktop"), "read", "cli")
    assert stat.S_IMODE(world.file.stat().st_mode) == 0o600
    assert [p.name for p in world.agentos.iterdir()] == ["config.toml"]


def test_acc_4_granting_a_folder_again_replaces_its_mode(world: World) -> None:
    desktop = world.folder("Desktop")
    world.store.add(desktop, "read", "cli")
    world.store.add(desktop, "write", "web")
    (grant,), warnings = world.store.load()
    assert (grant.mode, grant.channel, warnings) == ("write", "web", [])


def test_acc_4_a_grant_is_stored_as_the_resolved_path(world: World) -> None:
    real = world.folder("Real")
    (world.home / "link").symlink_to(real)
    world.store.add(world.home / "link" / ".." / "Real" / ".", "read", "cli")
    (grant,), _ = world.store.load()
    assert grant.path == str(real)


@pytest.mark.parametrize(
    "spelling",
    [
        "",
        "/",
        "/.",
        "/../home",
        "/Documents/..",
        "/DOCUMENTS/../.SSH",
        "/.ssh",
        "/Library/",
        "/.AGENTOS/x",
    ],
)
def test_acc_4_a_refused_place_is_never_saved_however_it_is_spelled(
    world: World, spelling: str
) -> None:
    world.folder("Library")
    world.folder(".ssh")
    world.folder("Documents")
    target = Path(str(world.home) + spelling)
    with pytest.raises(GrantError, match="cannot be granted") as raised:
        world.store.add(target, "write", "cli")
    assert str(os.path.realpath(target)) in str(raised.value)
    assert not world.file.exists()
    (event,) = world.events()
    assert (event.kind, event.outcome, event.actor) == (
        "grant_refused",
        "denied",
        Actor("user", "cli"),
    )
    assert event.detail == {"path": os.path.realpath(target), "mode": "write", "channel": "cli"}
    assert (event.user, type(event.id)) == (UserId.local(), UUID)


def test_acc_4_a_link_to_a_refused_place_is_refused(world: World) -> None:
    (world.home / "innocent").symlink_to(world.folder(".ssh"))
    with pytest.raises(GrantError):
        world.store.add(world.home / "innocent", "read", "cli")
    assert world.store.load() == ([], [])


def test_acc_4_a_path_that_is_not_a_folder_or_not_absolute_is_refused(world: World) -> None:
    (world.home / "note.txt").write_text("x")
    for bad, why in (
        (world.home / "note.txt", "is not a folder"),
        (world.home / "missing", "is not a folder"),
        (Path("Desktop"), "absolute"),
    ):
        with pytest.raises(GrantError, match=why) as raised:
            world.store.add(bad, "read", "cli")
        assert str(bad) in str(raised.value)
    assert not world.file.exists()


def test_acc_4_a_hand_edited_file_applies_only_the_safe_entries_and_warns(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    good = world.folder("Good")
    world.folder(".ssh")
    world.file.write_text(
        f'''
[[grants.folder]]
path = "{good}"
mode = "read"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "{world.home}/.ssh"
mode = "write"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "{world.home}"
mode = "write"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "{good}"
mode = "everything"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "relative/folder"
mode = "read"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "{world.home}/gone"
mode = "read"
given_at = {T0}
channel = "cli"

[[grants.folder]]
path = "{good}"
mode = "write"
given_at = "yesterday"
channel = "cli"
'''
    )
    grants, warnings = world.store.load()
    assert [(g.path, g.mode) for g in grants] == [(str(good), "read")]
    assert len(warnings) == 6
    assert sum(str(world.home / ".ssh") in w for w in warnings) == 1
    assert sum(f"grant {n} " in w and "malformed" in w for n in (4, 5, 7) for w in warnings) == 3
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "")
    refused_paths = sorted(
        str(e.detail["path"]) for e in world.events() if e.kind == "grant_refused"
    )
    assert refused_paths == sorted([str(world.home), str(world.home / ".ssh")])
    assert all(e.actor == Actor("system", "grants") for e in world.events())
    assert all(e.outcome == "denied" and e.user == UserId.local() for e in world.events())
    assert all(isinstance(e.id, UUID) for e in world.events())
    assert {"path", "channel"} == set(world.events()[0].detail)
    assert str(world.home / "gone") in "".join(warnings)


def test_acc_4_a_file_that_is_not_toml_gives_no_grants_and_a_warning(world: World) -> None:
    world.file.write_text("this is [not toml")
    grants, warnings = world.store.load()
    assert (grants, len(warnings)) == ([], 1)


def test_acc_4_a_missing_file_means_no_grants_and_no_warning(world: World) -> None:
    assert world.store.load() == ([], [])


def test_acc_4_a_link_in_the_file_that_points_at_a_refused_place_is_not_applied(
    world: World,
) -> None:
    (world.home / "innocent").symlink_to(world.folder(".ssh"))
    world.file.write_text(
        f'[[grants.folder]]\npath = "{world.home}/innocent"\nmode = "read"\n'
        'given_at = 1\nchannel = "cli"\n'
    )
    grants, warnings = world.store.load()
    assert (grants, len(warnings)) == ([], 1)


def test_acc_10_adding_and_removing_a_grant_are_audited_without_anything_else(
    world: World,
) -> None:
    desktop = world.folder("Desktop")
    world.store.add(desktop, "write", "mobile")
    assert world.store.remove(desktop, "cli") is True
    added, removed = world.events()
    assert (added.kind, added.outcome, added.actor.kind, added.actor.name) == (
        "grant_added",
        "ok",
        "user",
        "mobile",
    )
    assert added.detail == {"path": str(desktop), "mode": "write", "channel": "mobile"}
    assert (removed.kind, removed.outcome, removed.actor) == (
        "grant_removed",
        "ok",
        Actor("user", "cli"),
    )
    assert (added.user, removed.user) == (UserId.local(), UserId.local())
    assert isinstance(added.id, UUID)
    assert isinstance(removed.id, UUID)
    assert removed.detail == {"path": str(desktop), "mode": "write", "channel": "cli"}
    assert added.at == Timestamp(T0)
    assert world.store.load() == ([], [])


def test_acc_10_removing_a_folder_that_was_not_granted_changes_nothing(world: World) -> None:
    assert world.store.remove(world.folder("Desktop"), "cli") is False
    assert world.events() == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_acc_10_a_file_that_cannot_be_written_is_reported_and_audited(world: World) -> None:
    desktop = world.folder("Desktop")
    world.store.add(desktop, "read", "cli")
    before = world.file.read_text()
    world.agentos.chmod(0o500)
    try:
        with pytest.raises(GrantError):
            world.store.add(world.folder("Docs"), "write", "cli")
    finally:
        world.agentos.chmod(0o700)
    assert world.file.read_text() == before
    assert (world.events()[-1].kind, world.events()[-1].outcome) == ("grant_added", "error")


def test_acc_6_a_channel_that_could_hide_text_is_refused(world: World) -> None:
    for channel in ("", "a\nb", "x" * 65):
        with pytest.raises(GrantError):
            world.store.add(world.folder("Desktop"), "read", channel)
    assert world.events() == []


def test_acc_4_a_file_with_no_grant_list_is_empty_not_broken(world: World) -> None:
    world.file.write_text("# nothing yet\n")
    assert world.store.load() == ([], [])


def test_acc_4_an_entry_with_a_relative_path_or_a_bad_channel_is_never_applied(
    world: World,
) -> None:
    cases = (
        ('"."', '"cli"'),
        ('"Desktop"', '"cli"'),
        (f'"{world.folder("A")}"', '""'),
        (f'"{world.folder("B")}"', '"' + "x" * 65 + '"'),
        (f'"{world.folder("C")}"', '"a\\nb"'),
        ('"/tmp/\\u0007bell"', '"cli"'),
    )
    for path, channel in cases:
        world.file.write_text(
            f'[[grants.folder]]\npath = {path}\nmode = "read"\ngiven_at = 1\nchannel = {channel}\n'
        )
        assert world.store.load()[0] == [], (path, channel)


def test_acc_4_the_shortest_and_longest_channels_are_accepted(world: World) -> None:
    for name, channel in (("A", "x"), ("B", "y" * 64)):
        world.store.add(world.folder(name), "read", channel)
    assert sorted(g.channel for g in world.store.load()[0]) == ["x", "y" * 64]
    with pytest.raises(GrantError, match="channel"):
        world.store.add(world.folder("C"), "read", "z" * 65)


def test_acc_4_granting_another_folder_keeps_the_ones_already_granted(world: World) -> None:
    world.store.add(world.folder("A"), "read", "cli")
    world.store.add(world.folder("B"), "write", "cli")
    world.store.add(world.folder("A"), "write", "cli")
    grants, _ = world.store.load()
    assert sorted((Path(g.path).name, g.mode) for g in grants) == [("A", "write"), ("B", "write")]


def test_acc_4_the_folder_for_the_file_is_made_private_when_it_is_missing(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    audit = ListAuditLog()
    store = GrantStore(
        base / "new" / "agentos",
        user_home=base / "home",
        user=UserId.local(),
        clock=FixedClock(Timestamp(T0)),
        audit=audit,
    )
    (base / "desk").mkdir()
    store.add(base / "desk", "read", "cli")
    assert stat.S_IMODE((base / "new" / "agentos").stat().st_mode) == 0o700


def test_acc_10_a_file_that_cannot_be_replaced_is_reported_and_leaves_nothing_behind(
    world: World,
) -> None:
    world.file.mkdir()  # the file's place is taken, so the final step fails after the write
    with pytest.raises(GrantError, match="could not be written"):
        world.store.add(world.folder("Desktop"), "read", "cli")
    assert [p.name for p in world.agentos.iterdir()] == ["config.toml"]
    (event,) = world.events()
    assert (event.kind, event.outcome, event.actor) == (
        "grant_added",
        "error",
        Actor("user", "cli"),
    )
    assert event.detail == {"path": str(world.home / "Desktop"), "mode": "read", "channel": "cli"}


CONFIG = """# my settings
model = "ollama:llama"   # local

[files]
allowed = ["/work"]  # keep


[shell]
trusted = ["ls"]
"""


def test_acc_4_saving_a_grant_changes_only_the_grants_block_of_the_config(world: World) -> None:
    world.file.write_text(CONFIG)
    world.store.add(world.folder("Desktop"), "read", "cli")
    saved = world.file.read_text()
    assert saved.startswith(CONFIG.rstrip("\n"))
    assert "[[grants.folder]]" in saved
    assert parse_config(saved).grants.folder != ()
    world.store.add(world.folder("Docs"), "write", "cli")
    assert world.file.read_text().startswith(CONFIG.rstrip("\n"))


def test_acc_4_removing_the_last_grant_gives_back_the_config_as_it_was(world: World) -> None:
    world.file.write_text(CONFIG)
    desktop = world.folder("Desktop")
    world.store.add(desktop, "read", "cli")
    world.store.remove(desktop, "cli")
    assert world.file.read_text().rstrip("\n") == CONFIG.rstrip("\n")


def test_acc_4_a_grants_block_in_the_middle_keeps_its_place_and_the_rest_is_untouched(
    world: World,
) -> None:
    first = world.folder("A")
    world.file.write_text(
        "# top\n[files]\nallowed = []  # none\n\n[grants]\n\n[[grants.folder]]\n"
        f'path = "{first}"\nmode = "read"\ngiven_at = 1\nchannel = "cli"\n\n'
        "# last\n[shell]\ntrusted = []  # none\n"
    )
    world.store.add(world.folder("B"), "write", "cli")
    saved = world.file.read_text()
    assert saved.startswith("# top\n[files]\nallowed = []  # none\n")
    assert saved.endswith("# last\n[shell]\ntrusted = []  # none\n")
    assert saved.index("[files]") < saved.index("[[grants.folder]]") < saved.index("[shell]")
    assert sorted(Path(g.path).name for g in world.store.load()[0]) == ["A", "B"]


def test_acc_4_a_config_that_cannot_be_read_is_left_as_it_was(world: World) -> None:
    world.file.write_text("model = [broken")
    with pytest.raises(GrantError):
        world.store.add(world.folder("Desktop"), "read", "cli")
    assert world.file.read_text() == "model = [broken"


def test_acc_4_a_config_the_block_cannot_be_cut_out_of_cleanly_is_left_as_it_was(
    world: World,
) -> None:
    tricky = 'nested = [\n  ["a"],\n  ["grants"]\n]\n'
    world.file.write_text(tricky)
    with pytest.raises(GrantError):
        world.store.add(world.folder("Desktop"), "read", "cli")
    assert world.file.read_text() == tricky


def test_acc_4_grants_spread_over_the_file_are_gathered_into_one_block(world: World) -> None:
    a, b = world.folder("A"), world.folder("B")
    entry = 'path = "{}"\nmode = "read"\ngiven_at = 1\nchannel = "cli"\n'
    world.file.write_text(
        f"[[grants.folder]]\n{entry.format(a)}\n[shell]\ntrusted = []\n\n[[grants.folder]]\n"
        f"{entry.format(b)}"
    )
    world.store.add(world.folder("C"), "read", "cli")
    saved = world.file.read_text()
    assert saved.count("[[grants.folder]]") == 3
    assert "[shell]\ntrusted = []\n" in saved
    assert sorted(Path(g.path).name for g in world.store.load()[0]) == ["A", "B", "C"]


MARK = "# Folder grants. AgentOS writes this block; change it with /folders.\n"


def entry(path: Path, mode: str) -> str:
    return (
        f'[[grants.folder]]\npath = "{path}"\nmode = "{mode}"\ngiven_at = {T0}\nchannel = "cli"\n'
    )


def test_acc_4_the_block_goes_after_the_config_with_one_blank_line_between(world: World) -> None:
    a = world.folder("A")
    for before in ("", "x = 1\n", "x = 1", "x = 1\n\n", "# c\n\n\n"):
        world.file.write_text(before)
        world.store.remove(a, "cli")
        world.store.add(a, "read", "cli")
        expected = (
            (before.rstrip("\n") + "\n\n" if before.strip() else "") + MARK + entry(a, "read")
        )
        if before.endswith("\n\n"):
            expected = before + MARK + entry(a, "read")
        assert world.file.read_text() == expected, repr(before)
        world.store.remove(a, "cli")


def test_acc_4_changing_a_grant_in_place_leaves_one_marker_and_the_text_around_it(
    world: World,
) -> None:
    a, b = world.folder("A"), world.folder("B")
    head, tail = "x = 1\n\n", "\n# the shell\n[shell]\ntrusted = []\n"
    world.file.write_text(head + MARK + entry(a, "read") + tail)
    world.store.add(b, "read", "cli")
    expected = head + MARK + entry(a, "read") + "\n" + entry(b, "read") + tail
    assert world.file.read_text() == expected
    world.store.remove(b, "cli")
    assert world.file.read_text() == head + MARK + entry(a, "read") + tail


def test_acc_4_removing_the_block_at_the_end_takes_the_gap_before_it_and_nothing_else(
    world: World,
) -> None:
    a = world.folder("A")
    world.file.write_text("x = 1\n\n# note\ny = 2\n\n\n" + MARK + entry(a, "read"))
    world.store.remove(a, "cli")
    assert world.file.read_text() == "x = 1\n\n# note\ny = 2\n"


def test_acc_4_removing_a_block_before_a_table_keeps_the_gap_and_comments_above_that_table(
    world: World,
) -> None:
    a = world.folder("A")
    world.file.write_text("x = 1\n\n" + MARK + entry(a, "read") + "\n\n# the shell\n[shell]\n")
    world.store.remove(a, "cli")
    assert world.file.read_text() == "x = 1\n\n\n\n# the shell\n[shell]\n"


def test_acc_4_a_grants_entry_that_is_not_a_list_of_tables_gives_a_warning(world: World) -> None:
    for text in ('grants = "x"\n', "[grants]\nfolder = 5\n", "[grants]\nfolder = [1]\n"):
        world.file.write_text(text)
        grants, warnings = world.store.load()
        assert (grants, len(warnings)) == ([], 1), text


def test_acc_4_an_empty_grants_header_right_before_another_table_leaves_that_table_alone(
    world: World,
) -> None:
    a = world.folder("A")
    world.file.write_text("[grants]\n[shell]\ntrusted = []\n")
    world.store.add(a, "read", "cli")
    assert world.file.read_text() == MARK + entry(a, "read") + "[shell]\ntrusted = []\n"


@pytest.mark.parametrize("comments", ["# one\n# two\n", "  # indented\n", "\n# one\n"])
def test_acc_4_comments_above_the_next_table_stay_with_that_table(
    world: World, comments: str
) -> None:
    a = world.folder("A")
    world.file.write_text(f"[grants]\n{comments}[shell]\n")
    world.store.add(a, "read", "cli")
    assert world.file.read_text() == MARK + entry(a, "read") + comments + "[shell]\n"


def test_acc_4_a_grants_table_with_a_quoted_name_is_replaced_not_repeated(world: World) -> None:
    a = world.folder("A")
    world.file.write_text('["grants"]\nfolder = []\n')
    world.store.add(a, "read", "cli")
    assert world.file.read_text() == MARK + entry(a, "read")


def test_acc_2_a_session_grant_is_audited_as_not_saved_and_leaves_the_file_alone(
    world: World,
) -> None:
    work = world.folder("work")
    grant = world.store.hold(work, "write", "cli")
    assert (grant.path, grant.mode, grant.given_at, grant.channel) == (
        str(work),
        "write",
        Timestamp(T0),
        "cli",
    )
    assert not world.file.exists()
    assert world.store.load() == ([], [])
    (event,) = world.events()
    assert (event.kind, event.outcome, event.actor.kind) == ("grant_added", "ok", "user")
    assert event.detail == {"path": str(work), "mode": "write", "channel": "cli", "saved": False}


def test_acc_4_a_session_grant_to_a_forbidden_folder_is_refused_and_audited(world: World) -> None:
    with pytest.raises(GrantError):
        world.store.hold(world.home, "write", "cli")
    (event,) = world.events()
    assert (event.kind, event.outcome, event.actor.kind) == ("grant_refused", "denied", "user")
    assert event.detail == {"path": str(world.home), "mode": "write", "channel": "cli"}


def test_acc_10_a_no_is_audited_and_saves_nothing(world: World) -> None:
    work = world.folder("work")
    world.store.deny(work, "write", "cli")
    assert not world.file.exists()
    (event,) = world.events()
    assert (event.kind, event.outcome, event.actor.kind) == ("grant_refused", "denied", "user")
    assert event.detail == {"path": str(work), "mode": "write", "channel": "cli"}
