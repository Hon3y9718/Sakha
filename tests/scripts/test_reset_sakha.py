"""Light tests for the reset script (docs/PLAN.md, TST 1-7). The real computer is never touched."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from sakha.cli.daemon import DaemonError, ServerInfo
from scripts.reset_sakha import Machine, main, run_reset

SECRET = "sk-test-0123456789-never-print"
HOME_ENTRIES = (".sakha", ".sakha-connectors", "Sakha", ".agentos", "AgentOS")
SERVER = ServerInfo(pid=4242, address="127.0.0.1", port=8765, started=0.0, version="0.0.1")
INSTALL_CHECKS = {
    "uv": (["uv", "tool", "list"], "sakha v0.0.1\n- sakha\n"),
    "pipx": (["pipx", "list", "--short"], "sakha 0.0.1\n"),
    "brew": (["brew", "list", "--formula", "sakha"], "sakha\n"),
    "npm": (["npm", "ls", "-g", "--depth=0"], "/usr/lib\n`-- @sakha-ai/sakha@0.0.1\n"),
}
REMOVALS: dict[tuple[str, ...], str] = {
    ("uv", "tool", "uninstall", "sakha"): "uv",
    ("pipx", "uninstall", "sakha"): "pipx",
    ("brew", "uninstall", "sakha"): "brew",
    ("npm", "uninstall", "-g", "@sakha-ai/sakha"): "npm",
}


@dataclass
class World:
    """A pretend computer: real folders in a temporary place, fake keychain, programs, server."""

    user_home: Path
    environ: dict[str, str] = field(default_factory=dict[str, str])
    keychain: dict[tuple[str, str], str] = field(default_factory=dict[tuple[str, str], str])
    installed: set[str] = field(default_factory=set[str])
    server: ServerInfo | None = None
    failing: set[str] = field(default_factory=set[str])
    keep_keys: bool = False
    events: list[str] = field(default_factory=list[str])
    commands: list[list[str]] = field(default_factory=list[list[str]])
    lines: list[str] = field(default_factory=list[str])
    errors: list[str] = field(default_factory=list[str])
    answers: list[str] = field(default_factory=list[str])
    interactive: bool = False

    def snapshot(self) -> str:
        folders = "".join(
            "1" if os.path.lexists(self.user_home / name) else "0" for name in HOME_ENTRIES
        )
        return f"folders={folders} keys={len(self.keychain)}"

    # the keychain
    def get_password(self, service: str, username: str, /) -> str | None:
        return self.keychain.get((service, username))

    def delete_password(self, service: str, username: str, /) -> None:
        self.events.append(f"keychain {self.snapshot()}")
        if not self.keep_keys:
            self.keychain.pop((service, username), None)

    # programs
    def run(self, command: Sequence[str]) -> tuple[int, str]:
        self.commands.append(list(command))
        for tool, (check, text) in INSTALL_CHECKS.items():
            if list(command) == check:
                if tool in self.installed:
                    return 0, text
                return (1, "") if tool == "brew" else (0, "")
        tool = REMOVALS.get(tuple(command))
        if tool is not None:
            self.events.append(f"remove-{tool} {self.snapshot()}")
            if tool in self.failing:
                return 1, ""
            self.installed.discard(tool)
            return 0, ""
        return 0, "sakha 0.0.1"

    # the server
    def running(self, home: Path) -> ServerInfo | None:
        return self.server

    def stop(self, home: Path) -> ServerInfo | None:
        self.events.append(f"stop {self.snapshot()}")
        if "server" in self.failing:
            raise DaemonError("did not stop")
        info, self.server = self.server, None
        return info

    def ask(self, prompt: str) -> str:
        return self.answers.pop(0)

    def machine(self) -> Machine:
        return Machine(
            user_home=self.user_home,
            environ=self.environ,
            keychain=self,
            run=self.run,
            running=self.running,
            stop=self.stop,
            interactive=self.interactive,
            ask=self.ask,
            out=self.lines.append,
            err=self.errors.append,
        )

    def go(self, *argv: str) -> int:
        return run_reset(self.machine(), argv)

    @property
    def text(self) -> str:
        return "\n".join([*self.lines, *self.errors])


@pytest.fixture
def world(tmp_path: Path) -> World:
    user = tmp_path / "user"
    user.mkdir()
    (user / ".sakha").mkdir()
    (user / ".sakha" / "config.toml").write_text('model = "openai:gpt-4.1-mini"\n')
    (user / ".sakha" / "sakha.db").write_text("rows")
    (user / ".sakha-connectors").mkdir()
    (user / ".sakha-connectors" / "state.json").write_text("{}")
    for name in ("Sakha", ".agentos", "AgentOS"):
        (user / name).mkdir()
        (user / name / "note.txt").write_text("mine")
    w = World(user_home=user, installed={"uv", "pipx", "brew", "npm"}, server=SERVER)
    w.keychain = {("sakha", "OPENAI_API_KEY"): SECRET, ("sakha-remote", "server"): SECRET}
    return w


def left(w: World) -> list[str]:
    return [name for name in HOME_ENTRIES if os.path.lexists(w.user_home / name)]


def test_tst_1_a_dry_run_lists_everything_and_deletes_nothing(world: World) -> None:
    before = world.snapshot()
    assert world.go() == 0
    assert world.snapshot() == before
    assert world.installed == {"uv", "pipx", "brew", "npm"}
    assert world.server == SERVER
    assert not [c for c in world.commands if "uninstall" in c]
    shown = world.text
    for name in HOME_ENTRIES:
        assert str(world.user_home / name) in shown
    assert re.search(r"\.sakha\b.*\b2 files\b", shown)
    for name in ("OPENAI_API_KEY", "sakha-remote"):
        assert name in shown
    assert "4242" in shown
    for channel in ("uv tool", "pipx", "Homebrew", "npm"):
        assert channel in shown


def test_tst_1_a_dry_run_leaves_out_what_is_not_there(world: World) -> None:
    world.server = None
    world.installed = set()
    assert world.go() == 0
    assert "4242" not in world.text
    for channel in ("pipx", "Homebrew"):
        assert channel not in world.text


def test_tst_2_yes_stops_then_deletes_folders_then_keys_then_programs(world: World) -> None:
    assert world.go("--yes") == 0
    assert left(world) == []
    assert world.keychain == {}
    assert world.installed == set()
    assert world.server is None
    assert world.events[0] == "stop folders=11111 keys=2"
    assert world.events[1].startswith("keychain folders=00000")
    removals = [e for e in world.events if e.startswith("remove-")]
    assert len(removals) == 4
    assert all(e.endswith("folders=00000 keys=0") for e in removals)


def test_tst_2_typing_the_word_reset_goes_on(world: World) -> None:
    world.interactive, world.answers = True, ["reset"]
    assert world.go() == 0
    assert left(world) == []


@pytest.mark.parametrize("answer", ["y", "yes", "RESET!", ""])
def test_tst_2_any_other_answer_deletes_nothing(world: World, answer: str) -> None:
    before = world.snapshot()
    world.interactive, world.answers = True, [answer]
    assert world.go() == 1
    assert world.snapshot() == before
    assert world.server == SERVER


def test_tst_2_a_server_that_will_not_stop_leaves_everything(world: World) -> None:
    world.failing = {"server"}
    before = world.snapshot()
    assert world.go("--yes") == 1
    assert world.snapshot() == before
    assert world.installed == {"uv", "pipx", "brew", "npm"}


def test_tst_2_a_failed_program_removal_stops_the_rest(world: World) -> None:
    world.failing = {"uv"}
    assert world.go("--yes") == 1
    assert left(world) == []
    assert world.installed == {"pipx", "brew", "npm"}


@pytest.mark.parametrize("target", ["/", "home", "outside"])
def test_tst_3_refuses_a_home_that_is_not_clearly_sakhas(
    world: World, target: str, tmp_path: Path
) -> None:
    stuff = tmp_path / "stuff"
    stuff.mkdir()
    (stuff / "mine.txt").write_text("keep")
    world.environ["SAKHA_HOME"] = {"/": "/", "home": str(world.user_home), "outside": str(stuff)}[
        target
    ]
    before = world.snapshot()
    assert world.go("--yes") == 2
    assert world.snapshot() == before
    assert world.server == SERVER
    assert (stuff / "mine.txt").read_text() == "keep"


def test_tst_3_a_home_named_by_the_user_is_deleted_when_it_holds_sakha_files(
    world: World, tmp_path: Path
) -> None:
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "config.toml").write_text("x")
    world.environ["SAKHA_HOME"] = str(other)
    assert world.go("--yes") == 0
    assert not other.exists()


def test_tst_3_never_follows_a_link_out_of_a_folder(world: World, tmp_path: Path) -> None:
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (world.user_home / "Sakha" / "link").symlink_to(outside)
    assert world.go("--yes") == 0
    assert (outside / "keep.txt").read_text() == "keep"
    assert not (world.user_home / "Sakha").exists()


def test_tst_3_a_folder_that_is_itself_a_link_is_refused(world: World, tmp_path: Path) -> None:
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (world.user_home / "AgentOS" / "note.txt").unlink()
    (world.user_home / "AgentOS").rmdir()
    (world.user_home / "AgentOS").symlink_to(outside)
    assert world.go("--yes") == 2
    assert (outside / "keep.txt").read_text() == "keep"
    assert world.server == SERVER


def test_tst_3_an_env_file_is_never_deleted(world: World) -> None:
    (world.user_home / ".sakha" / ".env").write_text("OPENAI_API_KEY=x")
    world.go("--yes")
    assert (world.user_home / ".sakha" / ".env").read_text() == "OPENAI_API_KEY=x"


def test_tst_3_no_server_running_means_nothing_is_stopped(world: World) -> None:
    world.server = None
    world.go("--yes")
    assert not [e for e in world.events if e.startswith("stop")]


def test_tst_4_no_key_value_is_ever_printed(world: World) -> None:
    world.go()
    world.go("--yes")
    world.failing = {"npm"}
    world.go("--yes", "--install", "pypi")
    assert SECRET not in world.text


def test_tst_5_it_says_clean_only_when_nothing_is_left(world: World) -> None:
    assert world.go("--yes") == 0
    assert world.lines[-1] == "clean: nothing of Sakha is left"


def test_tst_5_it_names_every_leftover(world: World) -> None:
    world.keep_keys = True
    assert world.go("--yes") == 1
    assert "clean:" not in world.text
    assert "sakha/OPENAI_API_KEY" in world.text


@pytest.mark.parametrize(
    ("channel", "command"),
    [
        ("pypi", ["uv", "tool", "install", "sakha"]),
        ("brew", ["brew", "install", "Sakha-AI/sakha/sakha"]),
        ("npm", ["npm", "i", "-g", "@sakha-ai/sakha"]),
    ],
)
def test_tst_6_installs_from_the_chosen_channel_after_the_reset(
    world: World, channel: str, command: list[str]
) -> None:
    assert world.go("--yes", "--install", channel) == 0
    assert command in world.commands
    last_removal = ["npm", "uninstall", "-g", "@sakha-ai/sakha"]
    assert world.commands.index(command) > world.commands.index(last_removal)
    assert world.commands[-1] == ["sakha", "--version"]
    assert "sakha 0.0.1" in world.text


def test_tst_6_a_version_is_passed_to_the_channels_that_take_one(world: World) -> None:
    assert world.go("--yes", "--install", "pypi", "--version", "0.0.2") == 0
    assert ["uv", "tool", "install", "sakha==0.0.2"] in world.commands


def test_tst_6_the_script_channel_downloads_the_release_script(world: World) -> None:
    assert world.go("--yes", "--install", "script", "--version", "0.0.1") == 0
    script = next(c for c in world.commands if c[:2] == ["sh", "-c"])
    assert "https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh" in script[2]


def test_tst_6_checkout_installs_the_current_repository(world: World) -> None:
    assert world.go("--yes", "--install", "checkout") == 0
    command = next(c for c in world.commands if c[:3] == ["uv", "tool", "install"])
    assert (Path(command[-1]) / "pyproject.toml").is_file()


@pytest.mark.parametrize(
    "argv",
    [
        ["--install", "apt"],
        ["--install", "brew", "--version", "0.0.2"],
        ["--install", "checkout", "--version", "0.0.2"],
        ["--version", "0.0.2"],
        ["--install"],
        ["--bogus"],
        ["surprise"],
    ],
)
def test_tst_6_a_wrong_option_is_refused_before_anything_is_removed(
    world: World, argv: list[str]
) -> None:
    before = world.snapshot()
    assert world.go("--yes", *argv) == 2
    assert world.snapshot() == before
    assert world.server == SERVER
    assert world.errors


def test_tst_6_a_dry_run_says_what_it_would_install_and_installs_nothing(world: World) -> None:
    assert world.go("--install", "pypi") == 0
    assert "uv tool install sakha" in world.text
    assert ["uv", "tool", "install", "sakha"] not in world.commands


def test_tst_7_home_redirects_the_folders_and_leaves_the_rest_alone(
    world: World, tmp_path: Path
) -> None:
    test_home = tmp_path / "testhome"
    test_home.mkdir()
    (test_home / ".sakha").mkdir()
    (test_home / ".sakha" / "config.toml").write_text("x")
    (test_home / "Sakha").mkdir()
    before = world.snapshot()
    assert world.go("--yes", "--home", str(test_home)) == 0
    assert not (test_home / ".sakha").exists()
    assert not (test_home / "Sakha").exists()
    assert test_home.is_dir()
    assert world.snapshot() == before
    assert world.server == SERVER
    assert world.installed == {"uv", "pipx", "brew", "npm"}
    assert len(world.keychain) == 2


def test_tst_7_home_refuses_a_missing_folder(world: World, tmp_path: Path) -> None:
    assert world.go("--yes", "--home", str(tmp_path / "nope")) == 2
    assert world.errors


def test_tst_7_the_command_line_entry_refuses_bad_options(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--bogus"]) == 2
    assert capsys.readouterr().err
