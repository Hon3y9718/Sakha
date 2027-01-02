"""Light tests for the container script (docs/PLAN.md, TST-8). Docker is never started."""

import os
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "container_test.sh"
NAME = "sakha-test"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent-home"}
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, check=False
    )


def docker_lines(done: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in done.stdout.splitlines() if line.startswith("docker ")]


def test_tst_8_up_creates_one_container_published_on_the_local_address_only() -> None:
    done = run("up", "--version", "0.0.1", "--dry-run")
    assert done.returncode == 0
    create = docker_lines(done)[0]
    assert create.startswith(f"docker run -d --name {NAME} ")
    assert "-p 127.0.0.1:18765:8765" in create
    assert create.endswith("node:22-bookworm sleep infinity")
    assert len(re.findall(r"(?<!\S)-p\s", create)) == 1


def test_tst_8_up_never_mounts_a_folder_or_opens_the_machine() -> None:
    lines = "\n".join(docker_lines(run("up", "--version", "0.0.1", "--dry-run")))
    assert "docker run" in lines
    for forbidden in ("-v ", "--volume", "--mount", "--privileged", "--network", "--pid", "/Users"):
        assert forbidden not in lines


def test_tst_8_up_installs_the_tools_as_root_and_sakha_as_a_normal_user() -> None:
    lines = docker_lines(run("up", "--version", "0.0.1", "--dry-run"))
    tools = next(line for line in lines if "apt-get install" in line)
    assert f"exec -u root {NAME}" in tools
    for package in ("bubblewrap", "socat", "ripgrep", "git", "curl"):
        assert package in tools
    install = next(line for line in lines if "install.sh" in line)
    assert "exec -u node " in install
    assert f" {NAME} " in install
    assert "https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh" in install
    assert "| sh" not in install


def test_tst_8_up_says_how_to_open_a_shell() -> None:
    done = run("up", "--version", "0.0.1", "--dry-run")
    assert f"docker exec -it -u node {NAME} bash" in done.stdout


def test_tst_8_down_removes_that_one_container_and_nothing_else() -> None:
    done = run("down", "--dry-run")
    assert done.returncode == 0
    assert docker_lines(done) == [f"docker rm -f {NAME}"]


def test_tst_8_no_command_ever_names_another_container_or_prunes() -> None:
    every = [
        *docker_lines(run("up", "--version", "0.0.1", "--dry-run")),
        *docker_lines(run("down", "--dry-run")),
    ]
    assert len(every) >= 4
    for line in every:
        assert "prune" not in line
        assert not re.search(r"docker (stop|kill|rmi|volume|system|image|network)\b", line)
        if re.match(r"docker (rm|exec)\b", line):
            assert NAME in line


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["bogus"],
        ["up", "--dry-run"],
        ["up", "--bogus"],
        ["up", "--version"],
        ["up", "--version", "1.0; touch /tmp/x", "--dry-run"],
        ["down", "--version", "0.0.1"],
    ],
)
def test_tst_8_a_wrong_command_is_refused_and_runs_no_docker(args: list[str]) -> None:
    done = run(*args)
    assert done.returncode == 2
    assert docker_lines(done) == []
    assert done.stderr


def test_tst_8_the_script_is_valid_shell_and_executable() -> None:
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0
    assert os.access(SCRIPT, os.X_OK)
