"""Light tests for the reinstall wrapper (docs/PLAN.md, TST-7). No real program is ever run."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from scripts.reset_sakha import main

UNINSTALL = ["sakha", "uninstall", "--complete-removal"]


class Programs:
    """Records what would run; a command can be made to fail."""

    def __init__(self, failing: tuple[str, ...] = ()) -> None:
        self.calls: list[list[str]] = []
        self.failing = failing

    def __call__(self, command: Sequence[str]) -> int:
        self.calls.append(list(command))
        return 1 if command[0] in self.failing or " ".join(command) in self.failing else 0


def test_tst_7_it_wipes_with_the_uninstall_flag_and_nothing_else_when_no_install_is_asked() -> None:
    programs = Programs()
    assert main([], programs) == 0
    assert programs.calls == [UNINSTALL]


def test_tst_7_yes_is_passed_on_to_the_wipe() -> None:
    programs = Programs()
    assert main(["--yes"], programs) == 0
    assert programs.calls == [[*UNINSTALL, "--yes"]]


@pytest.mark.parametrize(
    ("argv", "command"),
    [
        (["--install", "pypi"], ["uv", "tool", "install", "sakha"]),
        (["--install", "pypi", "--version", "0.0.2"], ["uv", "tool", "install", "sakha==0.0.2"]),
        (["--install", "brew"], ["brew", "install", "Sakha-AI/sakha/sakha"]),
        (["--install", "npm"], ["npm", "i", "-g", "@sakha-ai/sakha"]),
        (["--install", "npm", "--version", "0.0.2"], ["npm", "i", "-g", "@sakha-ai/sakha@0.0.2"]),
    ],
)
def test_tst_7_it_installs_from_the_chosen_channel_after_the_wipe_and_checks_the_version(
    argv: list[str], command: list[str]
) -> None:
    programs = Programs()
    assert main(["--yes", *argv], programs) == 0
    assert programs.calls == [[*UNINSTALL, "--yes"], command, ["sakha", "--version"]]


def test_tst_7_the_script_channel_downloads_that_release_script_and_stops_if_it_fails() -> None:
    programs = Programs()
    assert main(["--install", "script", "--version", "0.0.1"], programs) == 0
    command = programs.calls[1]
    assert command[:2] == ["sh", "-c"]
    assert "https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh" in command[2]
    assert "| sh" not in command[2]


def test_tst_7_checkout_installs_the_current_repository() -> None:
    programs = Programs()
    assert main(["--install", "checkout"], programs) == 0
    install = programs.calls[1]
    assert install[:3] == ["uv", "tool", "install"]
    assert (Path(install[-1]) / "pyproject.toml").is_file()


@pytest.mark.parametrize(
    "argv",
    [
        ["--install", "apt"],
        ["--install", "script"],
        ["--install", "brew", "--version", "0.0.2"],
        ["--install", "checkout", "--version", "0.0.2"],
        ["--version", "0.0.2"],
        ["--install", "script", "--version", "0.0.1; touch /tmp/x"],
        ["--install", "npm", "--version", ""],
        ["--install"],
        ["--version"],
        ["--install", "pypi", "--install", "npm"],
        ["--yes", "--yes"],
        ["--bogus"],
        ["surprise"],
    ],
)
def test_tst_7_a_wrong_option_is_refused_before_anything_runs(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    programs = Programs()
    assert main(argv, programs) == 2
    assert programs.calls == []
    assert capsys.readouterr().err


def test_tst_7_a_wipe_that_did_not_finish_installs_nothing() -> None:
    programs = Programs(failing=("sakha",))
    assert main(["--install", "pypi"], programs) == 1
    assert programs.calls == [UNINSTALL]


def test_tst_7_a_failed_install_is_reported_and_the_version_is_not_checked() -> None:
    programs = Programs(failing=("uv",))
    assert main(["--yes", "--install", "pypi"], programs) == 1
    assert ["sakha", "--version"] not in programs.calls
