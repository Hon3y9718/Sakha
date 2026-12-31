"""Acceptance tests for `agentos uninstall` (docs/PLAN.md section 23, UNIN 1 to 7)."""

import os
import sqlite3
import stat
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.daemon import DaemonError, ServerInfo, ServerLock
from agentos.cli.uninstall import run_uninstall
from agentos.cli.usage import CLI_COMMANDS
from tests.support.keychain import FakeKeychain
from tests.support.terminal import Terminal

SECRET_VALUE = "sk-the-value-must-never-print-0123456789"
CONFIG = 'model = "openai:gpt-4.1"\n\n[secrets]\nopenai = "MY_OPENAI_NAME"\n'


class Outside:
    """The things uninstall reaches that are not files: the server and uv."""

    def __init__(self, term: Terminal) -> None:
        self.term = term
        self.seen: list[str] = []
        self.server: ServerInfo | None = None
        self.stop_error: DaemonError | None = None
        self.uv_code = 0
        self.uv_calls: list[Sequence[str]] = []

    def stop(self, home: Path) -> ServerInfo | None:
        self.seen.append(f"stop (home exists: {home.exists()})")
        if self.stop_error:
            raise self.stop_error
        return self.server

    def run_uv(self, command: Sequence[str]) -> int:
        self.seen.append(f"uv (home exists: {self.term.agentos.exists()})")
        self.uv_calls.append(command)
        return self.uv_code


def make(tmp_path: Path, *answers: str, interactive: bool = True) -> tuple[Terminal, Outside]:
    term = Terminal(tmp_path, *answers, interactive=interactive)
    term.agentos.mkdir(mode=0o700, parents=True)
    (term.agentos / "config.toml").write_text(CONFIG)
    db = sqlite3.connect(term.agentos / "agentos.db")
    db.execute("create table audit (what text)")
    db.execute("insert into audit values ('sent a note')")
    db.commit()
    db.close()
    (term.agentos / "logs").mkdir()
    (term.agentos / "logs" / "a.log").write_text("x" * 2048)
    (tmp_path / ".agentos-connectors" / "files").mkdir(parents=True)
    (tmp_path / ".agentos-connectors" / "files" / "state").write_text("state")
    term.keychain = FakeKeychain(
        {
            ("agentos", "MY_OPENAI_NAME"): SECRET_VALUE,
            ("agentos", "GEMINI_API_KEY"): SECRET_VALUE,
            ("agentos-remote", "server"): SECRET_VALUE,
            ("other-app", "token"): SECRET_VALUE,
        }
    )
    return term, Outside(term)


def uv_tool_prefix(tmp_path: Path) -> str:
    tools = tmp_path / ".local" / "share" / "uv" / "tools" / "agentos"
    tools.mkdir(parents=True)
    return str(tools)


def uninstall(term: Terminal, outside: Outside, *words: str, prefix: str = "/not/a/tool") -> int:
    return run_uninstall(
        term.env(), list(words), stop=outside.stop, run_uv=outside.run_uv, prefix=prefix
    )


def test_unin_1_lists_everything_with_sizes_and_deletes_nothing_before_the_word(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path, "", "no")
    lock = ServerLock.acquire(term.agentos)
    lock.record("127.0.0.1", 8123, 0.0, "1")
    uninstall(term, outside)
    lock.release()
    text = term.printed
    assert str(term.agentos) in text
    assert str(tmp_path / ".agentos-connectors") in text
    assert "MY_OPENAI_NAME" in text
    assert "GEMINI_API_KEY" in text
    assert "agentos-remote" in text
    assert str(os.getpid()) in text
    assert "KB" in text
    assert "git clone" in text
    assert ".venv" in text
    assert SECRET_VALUE not in text
    assert (term.agentos / "agentos.db").exists()
    assert (tmp_path / ".agentos-connectors").exists()
    assert len(term.keychain.items) == 4


def test_unin_1_a_home_that_is_not_there_is_said_plainly(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "uninstall")
    outside = Outside(term)
    assert uninstall(term, outside) == 0
    assert "not there" in term.printed


def test_unin_2_a_plain_y_deletes_nothing(tmp_path: Path) -> None:
    term, outside = make(tmp_path, "", "y")
    assert uninstall(term, outside) != 0
    assert (term.agentos / "agentos.db").exists()
    assert len(term.keychain.items) == 4
    assert outside.seen == []
    assert "nothing was deleted" in term.printed


def test_unin_2_the_typed_word_deletes_the_home_the_connector_state_and_the_keychain_names(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path, "", "uninstall")
    assert uninstall(term, outside) == 0
    assert not term.agentos.exists()
    assert not (tmp_path / ".agentos-connectors").exists()
    assert term.keychain.items == {("other-app", "token"): SECRET_VALUE}
    assert SECRET_VALUE not in term.printed
    assert tmp_path.exists()


def test_unin_2_yes_still_prints_the_list_and_asks_nothing(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    assert uninstall(term, outside, "--yes") == 0
    assert str(term.agentos) in term.printed
    assert not term.agentos.exists()


def test_unin_2_without_a_terminal_and_without_yes_it_refuses_and_deletes_nothing(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path, interactive=False)
    assert uninstall(term, outside) != 0
    assert "--yes" in term.printed
    assert (term.agentos / "agentos.db").exists()
    assert len(term.keychain.items) == 4
    assert outside.seen == []


def test_unin_2_a_keychain_entry_that_is_not_there_is_not_a_failure(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    term.keychain.items.clear()
    assert uninstall(term, outside, "--yes") == 0


def test_unin_3_keep_audit_writes_a_private_readable_copy_first(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    target = tmp_path / "saved.db"
    assert uninstall(term, outside, "--yes", "--keep-audit", str(target)) == 0
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    copy = sqlite3.connect(target)
    assert copy.execute("select what from audit").fetchall() == [("sent a note",)]
    copy.close()
    assert not term.agentos.exists()
    assert str(target) in term.printed


def test_unin_3_keep_audit_never_replaces_a_file_and_then_deletes_nothing(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    target = tmp_path / "saved.db"
    target.write_text("mine")
    assert uninstall(term, outside, "--yes", "--keep-audit", str(target)) != 0
    assert target.read_text() == "mine"
    assert (term.agentos / "agentos.db").exists()
    assert outside.seen == []


def test_unin_3_keep_audit_never_writes_through_a_link(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    victim = tmp_path / "victim"
    victim.write_text("mine")
    link = tmp_path / "link.db"
    link.symlink_to(victim)
    assert uninstall(term, outside, "--yes", "--keep-audit", str(link)) != 0
    assert victim.read_text() == "mine"
    assert (term.agentos / "agentos.db").exists()


def test_unin_3_keep_audit_refuses_a_place_that_is_about_to_be_deleted(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    inside = term.agentos / "logs" / "k.db"
    assert uninstall(term, outside, "--yes", "--keep-audit", str(inside)) != 0
    assert (term.agentos / "agentos.db").exists()
    assert outside.seen == []


def test_unin_3_interactively_it_asks_for_a_place_and_empty_means_no_copy(
    tmp_path: Path,
) -> None:
    target = tmp_path / "asked.db"
    term, outside = make(tmp_path, str(target), "uninstall")
    assert uninstall(term, outside) == 0
    assert target.exists()
    other = tmp_path / "second"
    term2, outside2 = make(other, "", "uninstall")
    assert uninstall(term2, outside2) == 0
    assert [p.name for p in other.iterdir()] == []


def test_unin_4_order_is_server_then_data_then_keychain_then_program(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    prefix = uv_tool_prefix(tmp_path)
    outside.server = ServerInfo(4242, "127.0.0.1", 8123, 0.0, "1")
    home_present_at_delete: list[bool] = []
    original = term.keychain.delete_password

    def watch(service: str, username: str, /) -> None:
        home_present_at_delete.append(term.agentos.exists())
        original(service, username)

    term.keychain.delete_password = watch  # type: ignore[method-assign]
    assert uninstall(term, outside, "--yes", prefix=prefix) == 0
    assert outside.seen == ["stop (home exists: True)", "uv (home exists: False)"]
    assert home_present_at_delete
    assert not any(home_present_at_delete)
    assert outside.uv_calls == [["uv", "tool", "uninstall", "agentos"]]
    assert "stopped the server" in term.printed
    assert term.keychain.items == {("other-app", "token"): SECRET_VALUE}


def test_unin_4_a_program_not_installed_as_a_uv_tool_is_left_and_said_so(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    assert uninstall(term, outside, "--yes") == 0
    assert outside.uv_calls == []
    assert "not installed as a uv tool" in term.printed


def test_unin_4_a_server_that_will_not_stop_means_nothing_is_deleted(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    outside.stop_error = DaemonError("process 7 did not stop")
    assert uninstall(term, outside, "--yes") != 0
    assert (term.agentos / "agentos.db").exists()
    assert len(term.keychain.items) == 4
    assert "did not stop" in term.printed


def test_unin_4_a_keychain_failure_stops_before_the_program_is_removed(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    prefix = uv_tool_prefix(tmp_path)
    term.keychain = FakeKeychain(error=RuntimeError("locked"))
    assert uninstall(term, outside, "--yes", prefix=prefix) != 0
    assert outside.uv_calls == []
    assert not term.agentos.exists()


def test_unin_4_a_failed_program_removal_is_reported(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    prefix = uv_tool_prefix(tmp_path)
    outside.uv_code = 3
    assert uninstall(term, outside, "--yes", prefix=prefix) != 0
    assert "uv tool uninstall" in term.printed


def test_unin_4_no_keychain_on_this_machine_is_not_a_failure(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    term.keychain = FakeKeychain(absent=True)
    assert uninstall(term, outside, "--yes") == 0


def test_unin_5_a_link_inside_the_home_is_removed_and_its_target_is_untouched(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "precious").write_text("keep me")
    (term.agentos / "folder-link").symlink_to(elsewhere, target_is_directory=True)
    (term.agentos / "file-link").symlink_to(elsewhere / "precious")
    assert uninstall(term, outside, "--yes") == 0
    assert (elsewhere / "precious").read_text() == "keep me"
    assert not term.agentos.exists()


def test_unin_5_a_connector_folder_that_is_a_link_is_removed_without_touching_its_target(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "precious").write_text("keep me")
    state = tmp_path / ".agentos-connectors"
    for child in sorted(state.rglob("*"), reverse=True):
        child.rmdir() if child.is_dir() else child.unlink()
    state.rmdir()
    state.symlink_to(elsewhere, target_is_directory=True)
    assert uninstall(term, outside, "--yes") == 0
    assert (elsewhere / "precious").read_text() == "keep me"
    assert not state.is_symlink()


def test_unin_5_a_home_that_is_itself_a_link_is_refused(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    real = tmp_path / "real"
    term.agentos.rename(real)
    term.agentos.symlink_to(real, target_is_directory=True)
    assert uninstall(term, outside, "--yes") == 2
    assert (real / "agentos.db").exists()


def test_unin_5_the_users_own_home_folder_is_refused(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    (tmp_path / "config.toml").write_text(CONFIG)
    term.environ["AGENTOS_HOME"] = str(tmp_path)
    assert uninstall(term, outside, "--yes") == 2
    assert (tmp_path / "config.toml").exists()
    assert (term.agentos / "agentos.db").exists()


def test_unin_5_a_folder_that_holds_the_users_home_is_refused(tmp_path: Path) -> None:
    term, outside = make(tmp_path / "inner")
    (tmp_path / "config.toml").write_text(CONFIG)
    term.environ["AGENTOS_HOME"] = str(tmp_path)
    assert uninstall(term, outside, "--yes") == 2
    assert (tmp_path / "inner" / ".agentos" / "agentos.db").exists()


@settings(max_examples=25, deadline=None)
@given(name=st.from_regex(r"[a-z]{1,8}", fullmatch=True).filter(lambda n: n != "agentos"))
def test_unin_5_a_folder_not_named_like_agentos_and_holding_none_of_its_files_is_refused(
    name: str,
) -> None:
    with tempfile.TemporaryDirectory() as directory:
        term = Terminal(Path(directory))
        other = Path(directory) / name
        other.mkdir()
        (other / "photo.jpg").write_text("x")
        term.environ["AGENTOS_HOME"] = str(other)
        assert uninstall(term, Outside(term), "--yes") == 2
        assert (other / "photo.jpg").exists()


def test_unin_5_a_folder_holding_agentos_files_is_accepted_whatever_it_is_called(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path)
    custom = tmp_path / "my-agent-data"
    term.agentos.rename(custom)
    term.environ["AGENTOS_HOME"] = str(custom)
    assert uninstall(term, outside, "--yes") == 0
    assert not custom.exists()


@pytest.mark.parametrize("own_file", ["config.toml", "agentos.db"])
def test_unin_5_one_of_agentos_own_files_is_enough_to_accept_a_differently_named_folder(
    tmp_path: Path, own_file: str
) -> None:
    term = Terminal(tmp_path)
    custom = tmp_path / "data"
    custom.mkdir()
    (custom / own_file).write_text("x")
    term.environ["AGENTOS_HOME"] = str(custom)
    assert uninstall(term, Outside(term), "--yes") == 0
    assert not custom.exists()


def test_unin_5_a_folder_named_dot_agentos_is_accepted_even_when_it_holds_little(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    term.agentos.mkdir()
    (term.agentos / "server.log").write_text("x")
    assert uninstall(term, Outside(term), "--yes") == 0
    assert not term.agentos.exists()


def test_unin_5_a_dotenv_file_in_the_home_is_never_deleted(tmp_path: Path) -> None:
    term, outside = make(tmp_path)
    (term.agentos / "logs" / ".env").write_text(f"KEY={SECRET_VALUE}")
    assert uninstall(term, outside, "--yes") == 0
    assert (term.agentos / "logs" / ".env").read_text() == f"KEY={SECRET_VALUE}"
    assert not (term.agentos / "agentos.db").exists()
    assert str(term.agentos / "logs" / ".env") in term.printed
    assert SECRET_VALUE not in term.printed


def test_unin_7_it_has_a_table_row_with_an_example() -> None:
    rows = [c for c in CLI_COMMANDS if c.name == "uninstall"]
    assert rows
    assert all(c.example.startswith("agentos uninstall") for c in rows)


@pytest.mark.parametrize(
    ("words", "reason"),
    [
        (["--keep-audit"], "--keep-audit needs a PATH"),
        (["--bogus"], "unknown option for uninstall: --bogus"),
        (["--yes", "--yes"], "--yes was given twice"),
        (["now"], "uninstall takes only --yes or --keep-audit PATH"),
    ],
)
def test_unin_7_wrong_arguments_say_what_is_wrong_and_delete_nothing(
    tmp_path: Path, words: list[str], reason: str
) -> None:
    term, _ = make(tmp_path)
    assert term.run("uninstall", *words) == 2
    assert reason in term.err[0]
    assert (term.agentos / "agentos.db").exists()
    assert len(term.keychain.items) == 4


def test_unin_7_help_shows_its_usage_and_example(tmp_path: Path) -> None:
    term, _ = make(tmp_path)
    assert term.run("uninstall", "--help") == 0
    assert "--keep-audit" in term.printed
    assert "example:" in term.printed
    assert (term.agentos / "agentos.db").exists()


def test_unin_7_any_casing_of_the_command_and_its_options_reaches_it(tmp_path: Path) -> None:
    term, _ = make(tmp_path, interactive=False)
    assert term.run("UNINSTALL", "--YES", "--Keep-Audit") == 2
    assert "--keep-audit needs a PATH" in term.err[0]
    term2, _ = make(tmp_path / "b", interactive=False)
    assert term2.run("Uninstall") != 0
    assert "--yes" in term2.printed
    assert (term2.agentos / "agentos.db").exists()


def test_unin_5_the_test_terminal_never_runs_a_real_outside_program(tmp_path: Path) -> None:
    run = Terminal(tmp_path).env().run_program
    assert run is not None
    with pytest.raises(AssertionError, match="outside program"):
        run(["uv", "tool", "uninstall", "agentos"])


REMOVE_COMMANDS = {
    ".local/share/uv/tools/agentos": "uv tool uninstall agentos",
    ".local/pipx/venvs/agentos": "pipx uninstall agentos",
    "opt/homebrew/Cellar/agentos/0.0.1/libexec": "brew uninstall agentos",
}


@pytest.mark.parametrize(("folder", "command"), REMOVE_COMMANDS.items())
def test_ins_8_it_names_the_remove_command_of_the_way_it_was_installed(
    tmp_path: Path, folder: str, command: str
) -> None:
    term, outside = make(tmp_path)
    prefix = tmp_path / folder
    prefix.mkdir(parents=True)
    assert uninstall(term, outside, "--yes", prefix=str(prefix)) == 0
    assert f"`{command}`" in term.printed
    assert [c for c in REMOVE_COMMANDS.values() if f"`{c}`" in term.printed] == [command]


def test_ins_8_an_unknown_way_of_installing_gets_a_plain_note_and_no_command(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path)
    assert uninstall(term, outside, "--yes", prefix=str(tmp_path / "somewhere")) == 0
    assert "cannot tell how AgentOS was installed" in term.printed
    assert not any(f"`{c}`" in term.printed for c in REMOVE_COMMANDS.values())


@pytest.mark.parametrize("folder", [f for f in REMOVE_COMMANDS if "uv/tools" not in f])
def test_ins_8_it_only_prints_a_remove_command_and_never_runs_one(
    tmp_path: Path, folder: str
) -> None:
    term, outside = make(tmp_path)
    prefix = tmp_path / folder
    prefix.mkdir(parents=True)
    assert uninstall(term, outside, "--yes", prefix=str(prefix)) == 0
    assert outside.uv_calls == []


def test_ins_8_a_uv_tool_install_also_names_the_npm_launcher_remove_command(
    tmp_path: Path,
) -> None:
    term, outside = make(tmp_path)
    assert uninstall(term, outside, "--yes", prefix=uv_tool_prefix(tmp_path)) == 0
    assert "`uv tool uninstall agentos`" in term.printed
    assert "npm uninstall -g @sakha-ai/sakha" in term.printed
