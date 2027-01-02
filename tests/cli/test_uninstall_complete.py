"""Acceptance tests for `sakha uninstall --complete-removal` (PLAN 33, TST 1 to 6)."""

import dataclasses
import shutil
from collections.abc import Sequence
from pathlib import Path

import pytest

from sakha.cli import oldnames
from sakha.cli.commands import run_cli
from sakha.cli.daemon import DaemonError, ServerInfo
from sakha.cli.uninstall import run_uninstall
from sakha.cli.usage import CLI_COMMANDS
from tests.cli.test_uninstall import SECRET_VALUE, make
from tests.support.keychain import FakeKeychain
from tests.support.terminal import Terminal

FLAG = "--complete-removal"
SERVER = ServerInfo(pid=4242, address="127.0.0.1", port=8765, started=0.0, version="1")
REMOVALS: dict[tuple[str, ...], str] = {
    ("uv", "tool", "uninstall", "sakha"): "uv",
    ("pipx", "uninstall", "sakha"): "pipx",
    ("brew", "uninstall", "sakha"): "brew",
    ("npm", "uninstall", "-g", "@sakha-ai/sakha"): "npm",
}
CHECKS: dict[tuple[str, ...], str] = {
    ("brew", "list", "--formula", "sakha"): "brew",
    ("npm", "ls", "-g", "@sakha-ai/sakha"): "npm",
}


class Computer:
    """What the wipe reaches outside the home folder: the server and the installed copies."""

    def __init__(
        self, term: Terminal, uv_dir: Path | None = None, pipx_dir: Path | None = None
    ) -> None:
        self.term = term
        self.events: list[str] = []
        self.calls: list[tuple[str, ...]] = []
        self.server: ServerInfo | None = None
        self.stop_error: DaemonError | None = None
        self.failing: set[str] = set()
        self.kept: set[str] = set()  # programs whose removal "succeeds" but leaves the copy
        self.missing: set[str] = set()  # programs that are not on this computer at all
        self.brew = True
        self.npm = True
        self.uv_dir = uv_dir or term.home / ".local" / "share" / "uv" / "tools" / "sakha"
        self.pipx_dir = pipx_dir or term.home / ".local" / "pipx" / "venvs" / "sakha"
        self.comes_back = False  # a program that writes its folder again while being removed
        for folder in (self.uv_dir, self.pipx_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def state(self) -> str:
        folders = "".join(
            "1" if (self.term.home / name).exists() else "0"
            for name in (
                ".sakha",
                ".sakha-connectors",
                "Sakha",
                oldnames.OLD_HOME_NAME,
                oldnames.OLD_WORKSPACE_NAME,
            )
        )
        ours = sum(
            1
            for service, _ in self.term.keychain.items
            if service.startswith(("sakha", oldnames.OLD_KEYCHAIN_SERVICE))
        )
        return f"folders={folders} keys={ours}"

    def stop(self, home: Path) -> ServerInfo | None:
        self.events.append(f"stop {self.state()}")
        if self.stop_error:
            raise self.stop_error
        server, self.server = self.server, None
        return server

    def run(self, command: Sequence[str]) -> int:
        key = tuple(command)
        self.calls.append(key)
        if key[0] in self.missing:
            return 127
        if key in CHECKS:
            return 0 if getattr(self, CHECKS[key]) else 1
        name = REMOVALS[key]
        self.events.append(f"remove-{name} {self.state()}")
        if name in self.failing:
            return 1
        if self.comes_back:
            (self.term.home / ".sakha").mkdir(exist_ok=True)
        if name not in self.kept:
            if name in ("brew", "npm"):
                setattr(self, name, False)
            else:
                shutil.rmtree(self.uv_dir if name == "uv" else self.pipx_dir)
        return 0

    def wipe(self, *words: str) -> int:
        return run_uninstall(
            self.term.env(), [FLAG, *words], stop=self.stop, run_uv=self.run, prefix="/not/a/tool"
        )


def setup(
    tmp_path: Path,
    *answers: str,
    interactive: bool = True,
    uv_dir: Path | None = None,
    pipx_dir: Path | None = None,
    environ: dict[str, str] | None = None,
) -> Computer:
    term, _ = make(tmp_path, *answers, interactive=interactive)
    term.environ.update(environ or {})
    for name in ("Sakha", oldnames.OLD_HOME_NAME, oldnames.OLD_WORKSPACE_NAME):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.txt").write_text("mine")
    (tmp_path / "Sakha" / "b.txt").write_text("mine too")
    term.keychain.items[(oldnames.OLD_KEYCHAIN_SERVICE, "GEMINI_API_KEY")] = SECRET_VALUE
    term.keychain.items[(oldnames.OLD_REMOTE_SERVICE, "server")] = SECRET_VALUE
    return Computer(term, uv_dir, pipx_dir)


def left(pc: Computer) -> list[str]:
    names = (
        ".sakha",
        ".sakha-connectors",
        "Sakha",
        oldnames.OLD_HOME_NAME,
        oldnames.OLD_WORKSPACE_NAME,
    )
    return [name for name in names if (pc.term.home / name).exists()]


def test_tst_1_the_list_names_the_extra_things_and_deletes_nothing_before_the_word(
    tmp_path: Path,
) -> None:
    pc = setup(tmp_path, "", "no")
    pc.server = SERVER
    assert pc.wipe() == 1
    shown = pc.term.printed
    assert str(tmp_path / "Sakha") in shown
    assert "2 files" in shown
    assert "your own files" in shown
    assert str(tmp_path / oldnames.OLD_HOME_NAME) in shown
    assert str(tmp_path / oldnames.OLD_WORKSPACE_NAME) in shown
    assert oldnames.OLD_REMOTE_SERVICE in shown
    for copy in ("uv tool", "pipx", "Homebrew", "npm"):
        assert copy in shown
    assert left(pc) == [
        ".sakha",
        ".sakha-connectors",
        "Sakha",
        oldnames.OLD_HOME_NAME,
        oldnames.OLD_WORKSPACE_NAME,
    ]
    assert len(pc.term.keychain.items) == 6
    assert [c for c in pc.calls if c not in CHECKS] == []


def test_tst_1_without_the_flag_nothing_extra_is_listed_or_removed(tmp_path: Path) -> None:
    pc = setup(tmp_path, "", "uninstall")
    assert run_uninstall(pc.term.env(), [], stop=pc.stop, run_uv=pc.run, prefix="/x") == 0
    assert str(tmp_path / "Sakha") not in pc.term.printed
    assert left(pc) == ["Sakha", oldnames.OLD_HOME_NAME, oldnames.OLD_WORKSPACE_NAME]
    assert (oldnames.OLD_KEYCHAIN_SERVICE, "GEMINI_API_KEY") in pc.term.keychain.items
    assert pc.calls == []


def test_tst_1_what_is_not_there_is_said_plainly_or_left_out(tmp_path: Path) -> None:
    pc = setup(tmp_path, "", "no")
    for name in ("Sakha", oldnames.OLD_HOME_NAME, oldnames.OLD_WORKSPACE_NAME):
        shutil.rmtree(tmp_path / name)
    shutil.rmtree(pc.pipx_dir)
    pc.brew = pc.npm = False
    pc.wipe()
    shown = pc.term.printed
    assert f"{tmp_path / 'Sakha'} (not there)" in shown
    assert "pipx" not in shown
    assert "Homebrew" not in shown
    assert "npm" not in shown


def test_tst_2_yes_goes_in_order_and_the_programs_go_last(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.server = SERVER
    assert pc.wipe("--yes") == 0
    assert pc.events[0] == "stop folders=11111 keys=5"
    removals = [e for e in pc.events if e.startswith("remove-")]
    assert len(removals) == 4
    assert all("folders=00000 keys=0" in e for e in removals)
    assert left(pc) == []
    assert pc.term.keychain.items == {("other-app", "token"): SECRET_VALUE}


@pytest.mark.parametrize(("answer", "code", "folders"), [("y", 1, 5), ("uninstall", 0, 0)])
def test_tst_2_only_the_typed_word_goes_on(
    tmp_path: Path, answer: str, code: int, folders: int
) -> None:
    pc = setup(tmp_path, "", answer)
    assert pc.wipe() == code
    assert len(left(pc)) == folders


def test_tst_2_no_terminal_and_no_yes_refuses_and_deletes_nothing(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    assert pc.wipe() == 2
    assert len(left(pc)) == 5
    assert (oldnames.OLD_KEYCHAIN_SERVICE, "GEMINI_API_KEY") in pc.term.keychain.items


def test_tst_2_a_server_that_will_not_stop_deletes_nothing(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.server = SERVER
    pc.stop_error = DaemonError("did not stop")
    assert pc.wipe("--yes") == 1
    assert len(left(pc)) == 5
    assert pc.brew
    assert pc.uv_dir.exists()


def test_tst_2_a_failed_removal_stops_the_later_ones(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.failing = {"brew"}
    assert pc.wipe("--yes") == 1
    assert left(pc) == []
    assert not pc.uv_dir.exists()
    assert pc.npm
    assert ("npm", "uninstall", "-g", "@sakha-ai/sakha") not in pc.calls
    assert "`brew uninstall sakha` failed" in pc.term.err[-1]


@pytest.mark.parametrize("kind", ["link", "file"])
def test_tst_3_a_workspace_that_is_a_link_or_a_file_is_refused_before_anything_is_deleted(
    tmp_path: Path, kind: str
) -> None:
    pc = setup(tmp_path, interactive=False)
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    shutil.rmtree(tmp_path / "Sakha")
    if kind == "link":
        (tmp_path / "Sakha").symlink_to(outside)
    else:
        (tmp_path / "Sakha").write_text("a file")
    pc.server = SERVER
    assert pc.wipe("--yes") == 2
    assert str(tmp_path / "Sakha") in pc.term.err[-1]
    assert (outside / "keep.txt").read_text() == "keep"
    assert (tmp_path / ".sakha" / "sakha.db").exists()
    assert pc.server == SERVER
    assert (oldnames.OLD_KEYCHAIN_SERVICE, "GEMINI_API_KEY") in pc.term.keychain.items


def test_tst_3_a_link_inside_the_workspace_is_not_followed(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (tmp_path / "Sakha" / "link").symlink_to(outside)
    assert pc.wipe("--yes") == 0
    assert (outside / "keep.txt").read_text() == "keep"
    assert not (tmp_path / "Sakha").exists()


def test_tst_3_an_env_file_is_never_deleted(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    (tmp_path / "Sakha" / ".env").write_text("OPENAI_API_KEY=x")
    pc.wipe("--yes")
    assert (tmp_path / "Sakha" / ".env").read_text() == "OPENAI_API_KEY=x"
    assert not (tmp_path / "Sakha" / "a.txt").exists()


def test_tst_3_a_program_that_is_not_on_this_computer_is_not_installed_not_a_failure(
    tmp_path: Path,
) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.missing = {"brew", "npm"}
    shutil.rmtree(pc.pipx_dir)
    assert pc.wipe("--yes") == 0
    assert ("brew", "uninstall", "sakha") not in pc.calls
    assert ("npm", "uninstall", "-g", "@sakha-ai/sakha") not in pc.calls
    assert ("uv", "tool", "uninstall", "sakha") in pc.calls


@pytest.mark.parametrize("failing", [frozenset[str](), frozenset({"npm"})])
def test_tst_4_no_secret_value_is_printed_on_success_or_failure(
    tmp_path: Path, failing: frozenset[str]
) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.failing = set(failing)
    pc.wipe("--yes")
    assert SECRET_VALUE not in pc.term.printed


def test_tst_4_no_secret_value_is_printed_in_the_list(tmp_path: Path) -> None:
    pc = setup(tmp_path, "", "no")
    pc.wipe()
    assert SECRET_VALUE not in pc.term.printed


def test_tst_5_it_says_clean_only_when_nothing_is_left(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    assert pc.wipe("--yes") == 0
    assert pc.term.out[-1] == "clean: nothing of Sakha is left"


def test_tst_5_no_keychain_on_the_computer_still_ends_clean(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.term.keychain = FakeKeychain(absent=True)
    assert pc.wipe("--yes") == 0
    assert pc.term.out[-1] == "clean: nothing of Sakha is left"


class StuckKeychain(FakeKeychain):
    """A keychain that says it deleted an entry but keeps it."""

    def delete_password(self, service: str, username: str, /) -> None:
        self.calls.append(("delete", service, username))


def test_tst_5_every_leftover_is_named_and_the_exit_is_1(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.term.keychain = StuckKeychain(pc.term.keychain.items)
    pc.kept = {"brew", "uv"}
    assert pc.wipe("--yes") == 1
    behind = [line for line in pc.term.err if line.startswith("left behind: ")]
    assert "left behind: keychain entry sakha/GEMINI_API_KEY" in behind
    assert f"left behind: keychain entry {oldnames.OLD_REMOTE_SERVICE}/server" in behind
    assert "left behind: the Homebrew copy" in behind
    assert "left behind: the uv tool copy" in behind
    assert "clean:" not in pc.term.printed
    assert SECRET_VALUE not in pc.term.printed


def test_tst_5_a_folder_that_comes_back_is_named_as_a_leftover(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    pc.comes_back = True
    assert pc.wipe("--yes") == 1
    assert f"left behind: {tmp_path / '.sakha'}" in pc.term.err


def test_tst_5_an_env_file_left_on_purpose_is_not_a_leftover(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    (tmp_path / "Sakha" / ".env").write_text("OPENAI_API_KEY=x")
    assert pc.wipe("--yes") == 0
    assert pc.term.out[-1] == "clean: nothing of Sakha is left"


def test_tst_6_the_flag_is_in_the_command_table_and_the_help(tmp_path: Path) -> None:
    row = next(c for c in CLI_COMMANDS if c.name == "uninstall")
    assert FLAG in row.usage
    term = Terminal(tmp_path)
    assert term.run("uninstall", "--help") == 0
    assert FLAG in term.printed


def test_tst_6_the_command_line_accepts_the_flag_and_lists_before_asking(tmp_path: Path) -> None:
    pc = setup(tmp_path, interactive=False)
    env = dataclasses.replace(pc.term.env(), run_program=pc.run)
    assert run_cli(["uninstall", FLAG], env) == 2
    assert ("brew", "list", "--formula", "sakha") in pc.calls
    assert str(tmp_path / "Sakha") in pc.term.printed
    assert len(left(pc)) == 5


def test_tst_1_a_uv_tool_in_a_chosen_tool_folder_is_found_and_removed(tmp_path: Path) -> None:
    chosen = tmp_path / "mytools" / "sakha"
    chosen.mkdir(parents=True)
    pc = setup(
        tmp_path,
        interactive=False,
        uv_dir=chosen,
        environ={"UV_TOOL_DIR": str(tmp_path / "mytools")},
    )
    assert pc.wipe("--yes") == 0
    assert ("uv", "tool", "uninstall", "sakha") in pc.calls
    assert not chosen.exists()


def test_tst_1_a_uv_tool_under_a_chosen_data_folder_is_found_and_removed(tmp_path: Path) -> None:
    chosen = tmp_path / "data" / "uv" / "tools" / "sakha"
    chosen.mkdir(parents=True)
    pc = setup(
        tmp_path,
        interactive=False,
        uv_dir=chosen,
        environ={"XDG_DATA_HOME": str(tmp_path / "data")},
    )
    assert pc.wipe("--yes") == 0
    assert ("uv", "tool", "uninstall", "sakha") in pc.calls
    assert not chosen.exists()


@pytest.mark.parametrize(
    ("folder", "environ"),
    [
        ("pipxhome/venvs/sakha", {"PIPX_HOME": "pipxhome"}),
        ("Library/Application Support/pipx/venvs/sakha", {}),
    ],
)
def test_tst_1_a_pipx_copy_is_found_wherever_pipx_keeps_it(
    tmp_path: Path, folder: str, environ: dict[str, str]
) -> None:
    where = tmp_path / folder
    where.mkdir(parents=True)
    pc = setup(
        tmp_path,
        interactive=False,
        pipx_dir=where,
        environ={name: str(tmp_path / value) for name, value in environ.items()},
    )
    assert pc.wipe("--yes") == 0
    assert ("pipx", "uninstall", "sakha") in pc.calls
    assert not where.exists()


def test_tst_1_a_copy_made_by_another_way_is_not_reported_as_a_program_left_behind(
    tmp_path: Path,
) -> None:
    pc = setup(tmp_path, "", "no")
    shutil.rmtree(pc.uv_dir)
    env = pc.term.env()
    run_uninstall(
        env, [FLAG], stop=pc.stop, run_uv=pc.run, prefix="/opt/homebrew/Cellar/sakha/1/libexec"
    )
    assert "another copy, Homebrew" in pc.term.printed
    assert "left where it is" not in pc.term.printed
