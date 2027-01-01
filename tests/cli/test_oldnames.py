"""The move from the old product name: home folder, keychain, variables and the old server."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sakha.cli.home import HomeError
from sakha.cli.oldnames import (
    HomeOutcome,
    HomeResult,
    KeychainOutcome,
    KeychainResult,
    migrate_home,
    migrate_keychain,
    old_server_message,
    old_variable_warnings,
)
from sakha.cli.startup import open_home
from tests.support.keychain import FakeKeychain as SharedKeychain
from tests.support.terminal import Terminal

SECRET = "sk-SENTINEL-4f9a1c"
OLD, NEW = "agentos", "sakha"


class FakeKeychain:
    def __init__(self, entries: dict[tuple[str, str], str] | None = None) -> None:
        self.entries = dict(entries or {})
        self.fail_set = False
        self.corrupt = False

    def get_password(self, service: str, username: str, /) -> str | None:
        return self.entries.get((service, username))

    def set_password(self, service: str, username: str, password: str, /) -> None:
        if self.fail_set:
            raise RuntimeError(f"locked {password}")
        self.entries[(service, username)] = password + "x" if self.corrupt else password

    def delete_password(self, service: str, username: str, /) -> None:
        del self.entries[(service, username)]


class Answers:
    def __init__(self, *answers: bool) -> None:
        self.left = list(answers)
        self.asked: list[str] = []

    def __call__(self, question: str) -> bool:
        self.asked.append(question)
        return self.left.pop(0) if self.left else False


def make_old(tmp_path: Path) -> tuple[Path, Path]:
    old, new = tmp_path / ".agentos", tmp_path / ".sakha"
    old.mkdir(mode=0o700)
    (old / "config.toml").write_text("x")
    (old / "config.toml").chmod(0o600)
    return old, new


def test_ren_4_yes_moves_the_folder_with_its_permissions(tmp_path: Path) -> None:
    old, new = make_old(tmp_path)
    ask = Answers(True)
    result = migrate_home(old, new, ask)
    assert result.outcome is HomeOutcome.MOVED
    assert not old.exists()
    assert (new / "config.toml").read_text() == "x"
    assert stat.S_IMODE(new.stat().st_mode) == 0o700
    assert stat.S_IMODE((new / "config.toml").stat().st_mode) == 0o600
    assert len(ask.asked) == 1
    assert "\n" not in ask.asked[0]


def test_ren_4_no_changes_nothing_and_asks_again_next_start(tmp_path: Path) -> None:
    old, new = make_old(tmp_path)
    first = Answers(False)
    assert migrate_home(old, new, first).outcome is HomeOutcome.DECLINED
    assert old.is_dir()
    assert not new.exists()
    second = Answers(False)
    migrate_home(old, new, second)
    assert len(second.asked) == 1


def test_ren_4_both_exist_changes_nothing_and_says_so(tmp_path: Path) -> None:
    old, new = make_old(tmp_path)
    new.mkdir()
    ask = Answers(True)
    result = migrate_home(old, new, ask)
    assert result.outcome is HomeOutcome.BOTH_EXIST
    assert result.message is not None
    assert not ask.asked
    assert (old / "config.toml").exists()
    assert list(new.iterdir()) == []


def test_ren_4_nothing_to_move_asks_nothing(tmp_path: Path) -> None:
    ask = Answers(True)
    assert migrate_home(tmp_path / "a", tmp_path / "b", ask).outcome is HomeOutcome.NOTHING
    (tmp_path / "b").mkdir()
    assert migrate_home(tmp_path / "a", tmp_path / "b", ask).outcome is HomeOutcome.NOTHING
    assert not ask.asked


def test_ren_4_symlinked_old_home_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "keep").write_text("k")
    old, new = tmp_path / ".agentos", tmp_path / ".sakha"
    old.symlink_to(target)
    ask = Answers(True)
    result = migrate_home(old, new, ask)
    assert result.outcome is HomeOutcome.REFUSED_LINK
    assert result.message is not None
    assert not ask.asked
    assert old.is_symlink()
    assert not new.exists()
    assert (target / "keep").read_text() == "k"


def test_ren_4_links_inside_are_moved_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("s")
    old, new = make_old(tmp_path)
    (old / "link").symlink_to(outside)
    migrate_home(old, new, Answers(True))
    assert (new / "link").is_symlink()
    assert (outside / "secret").read_text() == "s"


def test_ren_4_failed_rename_says_so_and_leaves_old_intact(tmp_path: Path) -> None:
    old, _ = make_old(tmp_path)
    new = tmp_path / "missing-parent" / ".sakha"
    result = migrate_home(old, new, Answers(True))
    assert result.outcome is HomeOutcome.FAILED
    assert result.message is not None
    assert (old / "config.toml").exists()


def test_ren_4_control_characters_in_paths_are_escaped(tmp_path: Path) -> None:
    old = tmp_path / ".agentos\x1b[2J"
    old.mkdir()
    ask = Answers(False)
    migrate_home(old, tmp_path / "n", ask)
    assert "\x1b" not in ask.asked[0]


def snapshot(root: Path) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for path in sorted(root.rglob("*")):
        found[str(path)] = path.read_text() if path.is_file() and not path.is_symlink() else None
    return found


@settings(deadline=None, max_examples=25)
@given(
    answer=st.booleans(),
    both=st.booleans(),
    linked=st.booleans(),
    name=st.text(alphabet="abcxyz", min_size=1, max_size=5),
)
def test_ren_4_nothing_outside_the_two_homes_is_touched(
    tmp_path_factory: pytest.TempPathFactory, answer: bool, both: bool, linked: bool, name: str
) -> None:
    root = tmp_path_factory.mktemp("w")
    sibling = root / "sibling"
    sibling.mkdir()
    (sibling / f"{name}.txt").write_text("keep")
    old, new = root / "home" / ".agentos", root / "home" / ".sakha"
    (root / "home").mkdir()
    if linked:
        old.symlink_to(sibling)
    else:
        old.mkdir()
        (old / "link").symlink_to(sibling)
    if both:
        new.mkdir()
    before = snapshot(sibling)
    migrate_home(old, new, Answers(answer))
    assert snapshot(sibling) == before


def stored(*names: str) -> FakeKeychain:
    return FakeKeychain({(OLD, n): f"{SECRET}-{n}" for n in names})


def test_ren_5_yes_copies_and_second_no_keeps_the_old(tmp_path: Path) -> None:
    kc = stored("a", "b")
    ask = Answers(True, False)
    result = migrate_keychain(kc, OLD, NEW, ["a", "b", "absent"], ask)
    assert result.outcome is KeychainOutcome.COPIED
    assert kc.entries[(NEW, "a")] == f"{SECRET}-a"
    assert kc.entries[(NEW, "b")] == f"{SECRET}-b"
    assert (OLD, "a") in kc.entries
    assert (NEW, "absent") not in kc.entries
    assert len(ask.asked) == 2


def test_ren_5_no_first_answer_copies_nothing() -> None:
    kc = stored("a")
    ask = Answers(False)
    result = migrate_keychain(kc, OLD, NEW, ["a"], ask)
    assert result.outcome is KeychainOutcome.DECLINED
    assert (NEW, "a") not in kc.entries
    assert len(ask.asked) == 1


def test_ren_5_second_yes_deletes_only_the_old_entries() -> None:
    kc = stored("a", "b")
    result = migrate_keychain(kc, OLD, NEW, ["a", "b"], Answers(True, True))
    assert result.outcome is KeychainOutcome.MOVED
    assert (OLD, "a") not in kc.entries
    assert (OLD, "b") not in kc.entries
    assert kc.entries[(NEW, "a")] == f"{SECRET}-a"


def test_ren_5_nothing_stored_asks_nothing() -> None:
    ask = Answers(True)
    result = migrate_keychain(FakeKeychain(), OLD, NEW, ["a"], ask)
    assert result.outcome is KeychainOutcome.NOTHING
    assert not ask.asked


def test_ren_5_mismatch_stops_leaves_old_and_names_only_the_entry() -> None:
    kc = stored("a")
    kc.corrupt = True
    ask = Answers(True, True)
    result = migrate_keychain(kc, OLD, NEW, ["a"], ask)
    assert result.outcome is KeychainOutcome.FAILED
    assert (OLD, "a") in kc.entries
    assert len(ask.asked) == 1
    assert any("a" in m for m in result.messages)
    assert SECRET not in " ".join(result.messages)


def test_ren_5_error_while_copying_never_shows_the_value() -> None:
    kc = stored("a")
    kc.fail_set = True
    ask = Answers(True, True)
    result = migrate_keychain(kc, OLD, NEW, ["a"], ask)
    assert result.outcome is KeychainOutcome.FAILED
    assert (OLD, "a") in kc.entries
    assert SECRET not in " ".join(result.messages)
    assert len(ask.asked) == 1


def test_ren_5_no_secret_in_questions_messages_or_output(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    kc = stored("a", "b")
    ask = Answers(True, True)
    result = migrate_keychain(kc, OLD, NEW, ["a", "b"], ask)
    seen = " ".join([*ask.asked, *result.messages])
    out = capsys.readouterr()
    assert SECRET not in seen + out.out + out.err + caplog.text


def test_ren_5_read_error_stops_without_copying() -> None:
    class Broken(FakeKeychain):
        def get_password(self, service: str, username: str, /) -> str | None:
            raise RuntimeError(SECRET)

    ask = Answers(True)
    result = migrate_keychain(Broken(), OLD, NEW, ["a"], ask)
    assert result.outcome is KeychainOutcome.FAILED
    assert SECRET not in " ".join(result.messages)
    assert not ask.asked


def test_ren_5_variables_warn_by_name_never_value() -> None:
    environ = {"AGENTOS_HOME": SECRET, "AGENTOS_LOG": "x", "SAKHA_HOME": "y", "OTHER": "z"}
    lines = old_variable_warnings(environ)
    assert len(lines) == 2
    assert any("AGENTOS_HOME" in line and "SAKHA_HOME" in line for line in lines)
    assert any("AGENTOS_LOG" in line and "SAKHA_LOG" in line for line in lines)
    assert SECRET not in " ".join(lines)
    assert old_variable_warnings({"SAKHA_HOME": "y"}) == []


def write_pid(home: Path, text: str) -> None:
    home.mkdir(exist_ok=True)
    (home / "server.pid").write_text(text)


def test_ren_4_live_old_server_tells_how_to_stop_it(tmp_path: Path) -> None:
    write_pid(tmp_path, json.dumps({"pid": 4242}))
    seen: list[int] = []

    def alive(pid: int) -> bool:
        seen.append(pid)
        return True

    message = old_server_message(tmp_path, alive)
    assert message is not None
    assert "agentos stop" in message
    assert seen == [4242]


def test_ren_4_dead_or_missing_old_server_says_nothing(tmp_path: Path) -> None:
    assert old_server_message(tmp_path, lambda _: True) is None
    write_pid(tmp_path, json.dumps({"pid": 4242}))
    assert old_server_message(tmp_path, lambda _: False) is None


@pytest.mark.parametrize("text", ["", "garbage", "{", '{"pid": "x"}', '{"pid": -1}', "[1]", "\x00"])
def test_ren_4_garbage_pid_file_is_tolerated(tmp_path: Path, text: str) -> None:
    write_pid(tmp_path, text)
    assert old_server_message(tmp_path, lambda _: True) is None


def test_ren_4_unreadable_pid_file_is_tolerated(tmp_path: Path) -> None:
    write_pid(tmp_path, "{}")
    (tmp_path / "server.pid").unlink()
    (tmp_path / "server.pid").mkdir()
    assert old_server_message(tmp_path, lambda _: True) is None
    assert os.path.isdir(tmp_path / "server.pid")


def test_ren_4_control_characters_become_visible_escapes(tmp_path: Path) -> None:
    old = tmp_path / ".agentos\x1b"
    old.mkdir()
    ask = Answers(False)
    migrate_home(old, tmp_path / "n", ask)
    assert ".agentos\\u001b" in ask.asked[0]


def test_ren_4_questions_and_messages_name_both_folders(tmp_path: Path) -> None:
    old, new = make_old(tmp_path)
    ask = Answers(True)
    moved = migrate_home(old, new, ask)
    assert str(old) in ask.asked[0]
    assert str(new) in ask.asked[0]
    assert moved.message is not None
    assert str(old) in moved.message
    assert str(new) in moved.message


def test_ren_4_both_exist_message_names_both_folders(tmp_path: Path) -> None:
    old, new = make_old(tmp_path)
    new.mkdir()
    message = migrate_home(old, new, Answers(True)).message
    assert message is not None
    assert str(old) in message
    assert str(new) in message


def test_ren_4_link_message_names_the_old_folder(tmp_path: Path) -> None:
    old = tmp_path / ".agentos"
    old.symlink_to(tmp_path)
    message = migrate_home(old, tmp_path / ".sakha", Answers(True)).message
    assert message is not None
    assert str(old) in message


def test_ren_4_old_path_that_is_a_file_is_ignored(tmp_path: Path) -> None:
    old = tmp_path / ".agentos"
    old.write_text("not a folder")
    ask = Answers(True)
    result = migrate_home(old, tmp_path / ".sakha", ask)
    assert result == HomeResult(HomeOutcome.NOTHING)
    assert not ask.asked
    assert old.read_text() == "not a folder"


def test_ren_4_failed_move_message_names_both_folders_and_the_reason(tmp_path: Path) -> None:
    old, _ = make_old(tmp_path)
    new = tmp_path / "missing-parent" / ".sakha"
    message = migrate_home(old, new, Answers(True)).message
    assert message is not None
    assert str(old) in message
    assert str(new) in message
    assert "No such file" in message


def test_ren_5_question_lists_the_entries_found() -> None:
    kc = stored("a", "b")
    ask = Answers(False)
    migrate_keychain(kc, OLD, NEW, ["a", "missing", "b"], ask)
    assert "a, b" in ask.asked[0]
    assert "missing" not in ask.asked[0]


def test_ren_5_unreadable_old_entry_is_named() -> None:
    class Broken(FakeKeychain):
        def get_password(self, service: str, username: str, /) -> str | None:
            raise RuntimeError(SECRET)

    result = migrate_keychain(Broken(), OLD, NEW, ["entry1"], Answers(True))
    assert result.messages
    assert "entry1" in result.messages[0]


def test_ren_5_failed_copy_names_the_entry() -> None:
    kc = stored("entry1")
    kc.corrupt = True
    result = migrate_keychain(kc, OLD, NEW, ["entry1"], Answers(True))
    assert len(result.messages) == 1
    assert "entry1" in result.messages[0]


def test_ren_5_failed_delete_is_reported_by_name_and_not_called_moved() -> None:
    class StuckDelete(FakeKeychain):
        def delete_password(self, service: str, username: str, /) -> None:
            if username == "b":
                raise RuntimeError(SECRET)
            super().delete_password(service, username)

    kc = StuckDelete({(OLD, n): f"{SECRET}-{n}" for n in ("a", "b")})
    result = migrate_keychain(kc, OLD, NEW, ["a", "b"], Answers(True, True))
    assert result.outcome is KeychainOutcome.FAILED
    assert len(result.messages) == 1
    assert result.messages[0].startswith("b:")
    assert SECRET not in result.messages[0]
    assert (OLD, "b") in kc.entries


def test_ren_5_clean_move_has_no_messages() -> None:
    result = migrate_keychain(stored("a"), OLD, NEW, ["a"], Answers(True, True))
    assert result == KeychainResult(KeychainOutcome.MOVED, ())


@pytest.mark.parametrize(("pid", "expected"), [(1, True), (0, False)])
def test_ren_4_pid_boundaries(tmp_path: Path, pid: int, expected: bool) -> None:
    write_pid(tmp_path, json.dumps({"pid": pid}))
    assert (old_server_message(tmp_path, lambda _: True) is not None) is expected


def _old_home(term: Terminal) -> Path:
    old = term.home / ".agentos"
    old.mkdir(mode=0o700)
    (old / "config.toml").write_text("model = 'x'\n")
    return old


def test_ren_4_start_moves_the_old_home_only_after_a_yes(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y", "n")
    old = _old_home(term)
    open_home(term.env())
    assert not old.exists()
    assert (term.sakha / "config.toml").read_text() == "model = 'x'\n"


def test_ren_4_start_with_a_no_keeps_the_old_home_and_creates_nothing_old(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "n")
    old = _old_home(term)
    open_home(term.env())
    assert (old / "config.toml").exists()
    assert not (term.sakha / "config.toml").exists()


def test_ren_4_start_without_a_terminal_asks_nothing_and_moves_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    old = _old_home(term)
    open_home(term.env())
    assert (old / "config.toml").exists()


def test_ren_4_start_refuses_while_the_old_server_runs(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    write_pid(_old_home(term), json.dumps({"pid": os.getpid()}))
    with pytest.raises(HomeError, match="agentos stop"):
        open_home(term.env())


def test_ren_5_start_copies_old_keys_after_the_first_yes_and_keeps_them_without_the_second(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "y", "n")
    term.keychain = SharedKeychain({("agentos", "OPENAI_API_KEY"): SECRET})
    open_home(term.env())
    assert term.keychain.items[("sakha", "OPENAI_API_KEY")] == SECRET
    assert ("agentos", "OPENAI_API_KEY") in term.keychain.items
    assert SECRET not in term.printed


def test_ren_5_old_variables_are_warned_about_without_their_value(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {"AGENTOS_LOG": SECRET}
    open_home(term.env())
    assert "SAKHA_LOG" in term.printed
    assert SECRET not in term.printed


def test_ren_5_start_also_copies_the_saved_remote_pairing(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y", "n", "y", "n")
    term.keychain = SharedKeychain({("agentos-remote", "server"): SECRET})
    open_home(term.env())
    assert term.keychain.items[("sakha-remote", "server")] == SECRET
    assert ("agentos-remote", "server") in term.keychain.items
    assert SECRET not in term.printed


def test_ren_4_old_server_message_says_how_to_clear_a_stale_pid_file(tmp_path: Path) -> None:
    write_pid(tmp_path, json.dumps({"pid": 5}))
    message = old_server_message(tmp_path, lambda _: True)
    assert message is not None
    assert str(tmp_path / "server.pid") in message
