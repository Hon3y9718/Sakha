"""Acceptance tests for read and write folders in the shell sandbox (docs/PLAN.md, ACC 3, 5, 9)."""

import asyncio
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agentos.core.config import PolicyConfig, ShellConfig
from agentos.core.gate import NeedsGrant, PermissionGate
from agentos.core.grants import Grant
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.time import Timestamp
from agentos.core.tools import Refused, Safe, ToolError, ToolRegistry
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerClient
from agentos.tools.shell import ShellTool, sandbox_config

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")


@dataclass(frozen=True)
class World:
    work: Path  # read and write
    docs: Path  # granted for reading
    outside: Path
    pidfile: Path
    tool: ShellTool
    folders: AllowedFolders


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    base = tmp_path.resolve()
    work, docs, outside, home = base / "work", base / "home" / "Docs", base / "out", base / "home"
    for folder in (work, docs, outside, home / ".agentos"):
        folder.mkdir(parents=True, exist_ok=True)
    grant = Grant(str(docs), "read", Timestamp(1), "cli")
    folders = AllowedFolders([work], home, home / ".agentos", [grant])
    pidfile = base / "pids"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "LANG": "en_US.UTF-8"}
    runner = RunnerClient([sys.executable, FAKE, "echo_run", str(pidfile)], env)
    tool = ShellTool(
        folders,
        ShellConfig.model_validate({"trusted": ["touch"]}),
        runner,
        trusted=(("touch",),),
        home=home,
        agentos_home=home / ".agentos",
    )
    yield World(work, docs, outside, pidfile, tool, folders)
    folders.close()


def config_of(world: World, cwd: Path) -> dict[str, Any]:
    output = asyncio.run(world.tool.run({"command": "ls", "cwd": str(cwd)}))
    request = json.loads(output.for_model.split("--- stdout ---\n", 1)[1])
    return request["config"]["filesystem"]


def test_acc_5_in_a_read_folder_only_read_only_commands_run(world: World) -> None:
    args: JsonObject = {"command": "ls -la", "cwd": str(world.docs)}
    assert isinstance(world.tool.assess(args), Safe)
    assert asyncio.run(world.tool.run(args)).for_model.startswith("exit code 0")


@pytest.mark.parametrize(
    "command", ["touch new.txt", "rm old.txt", "python script.py", "echo hi > f", "git commit -m x"]
)
def test_acc_5_in_a_read_folder_anything_above_read_only_is_refused_with_a_reason(
    world: World, command: str
) -> None:
    args: JsonObject = {"command": command, "cwd": str(world.docs)}
    risk = world.tool.assess(args)
    assert isinstance(risk, Refused)
    assert "only granted for reading" in risk.reason
    with pytest.raises(ToolError, match="only granted for reading"):
        asyncio.run(world.tool.run(args))
    assert not world.pidfile.exists()


def test_acc_5_in_a_write_folder_commands_are_judged_as_before(world: World) -> None:
    assert isinstance(world.tool.assess({"command": "touch a", "cwd": str(world.work)}), Safe)
    assert not isinstance(world.tool.assess({"command": "ls", "cwd": str(world.work)}), Refused)


def test_acc_9_a_read_folder_can_be_read_in_the_sandbox_but_not_written(world: World) -> None:
    rules = config_of(world, world.docs)
    assert str(world.docs) in rules["allowRead"]
    assert str(world.work) in rules["allowRead"]
    assert str(world.docs) not in rules["allowWrite"]
    assert str(world.work) in rules["allowWrite"]
    assert len(rules["allowWrite"]) == 2  # the write folder and the run's own scratch folder


def test_acc_9_a_folder_that_becomes_writable_is_writable_in_the_next_run(world: World) -> None:
    world.folders.add(world.docs, "write")
    assert str(world.docs) in config_of(world, world.docs)["allowWrite"]


def test_acc_9_write_roots_default_to_every_root() -> None:
    rules: Any = sandbox_config(
        roots=["/a", "/b"], scratch="/s", home="/h", agentos_home="/ah", read_only=[],
        allowed_domains=[],
    )  # fmt: skip
    assert rules["filesystem"]["allowWrite"] == ["/a", "/b", "/s"]
    rules = sandbox_config(
        roots=["/a", "/b"], scratch="/s", home="/h", agentos_home="/ah", read_only=[],
        allowed_domains=[], write_roots=["/b"],
    )  # fmt: skip
    assert rules["filesystem"]["allowRead"] == ["/a", "/b", "/s"]
    assert rules["filesystem"]["allowWrite"] == ["/b", "/s"]


def test_acc_3_a_working_directory_outside_every_folder_needs_a_grant(world: World) -> None:
    registry = ToolRegistry()
    registry.register(world.tool)
    call = ToolCall("c1", "shell", {"command": "ls", "cwd": str(world.outside)})
    decision = PermissionGate(PolicyConfig(), world.folders).decide(registry, call)
    assert decision == NeedsGrant(str(world.outside), False)
    assert not world.pidfile.exists()


def test_acc_6_the_shell_sandbox_never_lets_a_command_write_the_agentos_home() -> None:
    rules: Any = sandbox_config(
        roots=["/h"], scratch="/s", home="/h", agentos_home="/h/.agentos", read_only=[],
        allowed_domains=[],
    )  # fmt: skip
    assert "/h/.agentos" in rules["filesystem"]["denyWrite"]
    assert "/h/.agentos" not in rules["filesystem"]["allowWrite"]


def _deny(root: Path, **more: Any) -> tuple[list[str], list[str]]:
    rules: Any = sandbox_config(
        roots=[str(root)], scratch="/s", home="/h", agentos_home="/ah", read_only=[],
        allowed_domains=[], **more,
    )  # fmt: skip
    return rules["filesystem"]["denyRead"], rules["filesystem"]["denyWrite"]


def test_linux_deny_existing_protected_files_are_named_for_reading_and_writing(
    tmp_path: Path,
) -> None:
    (tmp_path / "id_rsa").write_text("k")
    (tmp_path / ".env.local").write_text("k")
    (tmp_path / "sub" / ".ssh").mkdir(parents=True)
    (tmp_path / "sub" / "client_secret_x.json").write_text("k")
    (tmp_path / "a" / ".aws").mkdir(parents=True)
    (tmp_path / "a" / ".aws" / "credentials").write_text("k")
    (tmp_path / "a" / "credentials").write_text("not protected")
    (tmp_path / "r" / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / "r" / ".git" / "config").write_text("k")
    (tmp_path / "r" / ".git" / "HEAD").write_text("ok")
    expected = [
        tmp_path / "id_rsa",
        tmp_path / ".env.local",
        tmp_path / "sub" / ".ssh",
        tmp_path / "sub" / "client_secret_x.json",
        tmp_path / "a" / ".aws" / "credentials",
        tmp_path / "r" / ".git" / "hooks",
        tmp_path / "r" / ".git" / "config",
    ]
    for listed in _deny(tmp_path):
        for path in expected:
            assert str(path) in listed
        assert str(tmp_path / "a" / "credentials") not in listed
        assert str(tmp_path / "r" / ".git" / "HEAD") not in listed
        assert f"{tmp_path}/**/.env*" in listed or f"{tmp_path}/**/.ssh" in listed


def test_linux_deny_an_unreadable_folder_does_not_stop_the_search(tmp_path: Path) -> None:
    (tmp_path / "a_locked").mkdir()
    (tmp_path / "b_open").mkdir()
    (tmp_path / "b_open" / "id_rsa").write_text("k")
    (tmp_path / "a_locked").chmod(0)
    try:
        for listed in _deny(tmp_path):
            assert str(tmp_path / "b_open" / "id_rsa") in listed
    finally:
        (tmp_path / "a_locked").chmod(0o700)


def test_linux_deny_leaves_harmless_names_out(tmp_path: Path) -> None:
    for name in ("id_rsa.pub", "ok.txt", "notes.md"):
        (tmp_path / name).write_text("x")
    for listed in _deny(tmp_path):
        assert not any(str(tmp_path / name) in listed for name in ("id_rsa.pub", "ok.txt"))
        assert str(tmp_path / "notes.md") not in listed


def test_linux_deny_keeps_the_glob_entries_for_macos(tmp_path: Path) -> None:
    read, write = _deny(tmp_path)
    for listed in (read, write):
        assert f"{tmp_path}/**/.env*" in listed
        assert "/**/id_rsa" in listed
    assert f"{tmp_path}/**/.git/hooks" in write


def test_linux_deny_does_not_follow_symlinked_folders(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "id_rsa").write_text("k")
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    read, write = _deny(root)
    for listed in (read, write):
        assert not any("id_rsa" in entry and "/**/" not in entry for entry in listed)


def test_linux_deny_skips_vendored_folders(tmp_path: Path) -> None:
    for folder in ("node_modules/pkg", ".venv/lib"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "id_rsa").write_text("k")
    read, _ = _deny(tmp_path)
    assert not any("id_rsa" in entry and "/**/" not in entry for entry in read)


def test_linux_deny_stops_at_eight_levels_down(tmp_path: Path) -> None:
    near = tmp_path.joinpath(*"abcdefg")
    far = tmp_path.joinpath(*"abcdefghij")
    far.mkdir(parents=True)
    (near / "id_rsa").write_text("k")
    (far / "id_rsa").write_text("k")
    read, _ = _deny(tmp_path)
    assert str(near / "id_rsa") in read
    assert str(far / "id_rsa") not in read


def test_linux_deny_over_the_entry_cap_still_returns_a_config(tmp_path: Path) -> None:
    for number in range(210):
        folder = tmp_path / f"d{number:03}"
        folder.mkdir()
        for file in range(110):
            (folder / f"f{file}.txt").write_text("x")
    (tmp_path / "zzz").mkdir()
    (tmp_path / "zzz" / "id_rsa").write_text("k")
    read, write = _deny(tmp_path)
    assert f"{tmp_path}/**/.env*" in read
    assert str(tmp_path / "zzz" / "id_rsa") not in read
    assert len(read) < 500
    assert len(write) < 500


def test_linux_deny_is_sorted_and_the_same_every_time(tmp_path: Path) -> None:
    for name in ("id_rsa", "b.pem", "a.key", ".netrc"):
        (tmp_path / name).write_text("k")
    first = _deny(tmp_path)
    assert first == _deny(tmp_path)
    found = [entry for entry in first[0] if entry.startswith(str(tmp_path / ""))]
    concrete = [entry for entry in found if "*" not in entry]
    assert concrete == sorted(concrete)
    assert len(concrete) == len(set(concrete)) == 4
