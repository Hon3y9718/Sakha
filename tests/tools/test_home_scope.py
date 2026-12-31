"""Acceptance tests for the server's home-wide scope in the file tools and shell (ACD 9 to 11)."""

import asyncio
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.config import PolicyConfig, ShellConfig
from agentos.core.gate import NeedsApproval, PermissionGate
from agentos.core.grants import Grant, fold
from agentos.core.models import ToolCall
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError, ToolRegistry
from agentos.tools.files import ListDirTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerClient
from agentos.tools.shell import ShellTool, sandbox_config
from agentos.tools.writes import WriteFileTool

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")
REFUSED_IN_HOME = [
    ".agentos/config.toml",
    ".agentos/agentos.db",
    ".ssh/id_ed25519",
    ".gnupg/pubring.kbx",
    ".aws/credentials",
    ".azure/token",
    ".kube/config",
    ".config/gcloud/credentials.db",
    "Library/Keychains/login.keychain-db",
    "docs/.env",
    "docs/.env.local",
    "docs/repo/.git/config",
    "login.keychain",
    ".zshrc",
    ".bash_profile",
    ".zshenv",
    ".profile",
]


@dataclass(frozen=True)
class World:
    base: Path
    home: Path
    agentos: Path
    folders: AllowedFolders


def make_world(base: Path) -> World:
    home = base / "home"
    (base / "etc").mkdir()
    (base / "otherhome").mkdir()
    for name in (".agentos", ".ssh", ".gnupg", ".aws", "Library", "docs", "AgentOS"):
        (home / name).mkdir(parents=True)
    (home / "docs" / "note.txt").write_text("hello")
    (home / ".agentos" / "config.toml").write_text("secret")
    (home / "link").symlink_to(home / ".agentos")
    (home / "etclink").symlink_to(base / "etc")
    (home / "otherlink").symlink_to(base / "otherhome")
    workspace = Grant(str(home / "AgentOS"), "write", Timestamp(1), "workspace")
    folders = AllowedFolders([], home, home / ".agentos", [workspace], home_wide=True)
    return World(base, home, home / ".agentos", folders)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    made = make_world(tmp_path.resolve())
    yield made
    made.folders.close()


def test_acd_10_the_whole_home_is_readable_and_writable_with_no_grant_for_it(world: World) -> None:
    with world.folders.resolve("~/docs/note.txt") as target:
        assert target.path == str(world.home / "docs" / "note.txt")
    with world.folders.resolve("~/docs/new.txt", write=True) as target:
        assert target.path == str(world.home / "docs" / "new.txt")
    assert str(world.home) in world.folders.paths
    assert str(world.home) in world.folders.write_paths


def test_acd_10_a_relative_path_still_starts_in_the_workspace(world: World) -> None:
    with world.folders.resolve("a.txt", write=True) as target:
        assert target.path == str(world.home / "AgentOS" / "a.txt")


def test_acd_10_without_the_wide_scope_the_home_is_not_reachable(world: World) -> None:
    narrow = AllowedFolders(
        [],
        world.home,
        world.agentos,
        [Grant(str(world.home / "AgentOS"), "write", Timestamp(1), "w")],
    )
    try:
        with pytest.raises(ToolError):
            narrow.resolve("~/docs/note.txt")
    finally:
        narrow.close()


@pytest.mark.parametrize("name", REFUSED_IN_HOME)
@pytest.mark.parametrize("write", [False, True])
def test_acd_10_the_places_that_stay_refused_inside_the_home(
    world: World, name: str, write: bool
) -> None:
    for spelling in (name, name.upper(), name.title()):
        with pytest.raises(ToolError):
            world.folders.resolve(f"~/{spelling}", write=write)
        with pytest.raises(ToolError):
            world.folders.resolve(f"{world.home}/{spelling}", write=write)


@pytest.mark.parametrize(
    "raw",
    [
        "/",
        "/etc/passwd",
        "~/../otherhome/x",
        "~/docs/../../otherhome",
        "~/docs/../.ssh/id",
    ],
)
def test_acd_10_nothing_outside_the_home_is_reachable(world: World, raw: str) -> None:
    with pytest.raises(ToolError):
        world.folders.resolve(raw)


@pytest.mark.parametrize("raw", ["~/link/config.toml", "~/etclink/passwd", "~/otherlink/x"])
def test_acd_10_a_link_in_the_home_never_leads_out_or_into_the_agentos_home(
    world: World, raw: str
) -> None:
    with pytest.raises(ToolError):
        world.folders.resolve(raw)
    with pytest.raises(ToolError):
        world.folders.resolve(raw, write=True)


def test_acd_10_a_listing_of_the_home_leaves_out_the_refused_names(world: World) -> None:
    out = asyncio.run(ListDirTool(world.folders).run({"path": "~"})).for_model
    assert "docs" in out
    for name in (".ssh", ".gnupg", ".aws", ".agentos", "Library"):
        assert name not in out


def test_acd_10_writing_in_the_home_creates_the_file_and_never_the_refused_places(
    world: World,
) -> None:
    tool = WriteFileTool(world.folders)
    asyncio.run(tool.run({"path": "~/docs/new.txt", "content": "x"}))
    assert (world.home / "docs" / "new.txt").read_text() == "x"
    with pytest.raises(ToolError):
        asyncio.run(tool.run({"path": "~/.ssh/authorized_keys", "content": "x"}))
    assert not (world.home / ".ssh" / "authorized_keys").exists()


NAMES = st.sampled_from(
    [
        "..", ".", "docs", "link", "etclink", "otherlink", ".agentos", ".AGENTOS", ".ssh",
        ".SSH", ".gnupg", ".aws", "Library", "LIBRARY", "config.toml", "passwd", "otherhome",
        "note.txt", ".zshrc", ".env", ".git", "config", "etc", "home", "x",
    ]
)  # fmt: skip


def _parts(path: Path) -> tuple[str, ...]:
    return fold(tuple(part for part in str(path).split("/") if part))


@settings(max_examples=300, deadline=None)
@given(
    names=st.lists(NAMES, min_size=1, max_size=6),
    start=st.sampled_from(["~", "/", "", "HOME"]),
    write=st.booleans(),
)
def test_acd_10_no_spelling_of_a_path_reaches_a_refused_place(
    names: list[str], start: str, write: bool
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        world = make_world(Path(folder).resolve())
        try:
            head = str(world.home) if start == "HOME" else start
            try:
                target = world.folders.resolve("/".join([head, *names]), write=write)
            except ToolError:
                return
            with target:
                real = _parts(Path(os.path.realpath(target.path)))
            refused = [
                _parts(world.agentos),
                *(_parts(world.home / n) for n in (".ssh", ".gnupg", ".aws", "Library", ".zshrc")),
                _parts(world.base / "etc"),
                _parts(world.base / "otherhome"),
            ]
            assert real[: len(_parts(world.home))] == _parts(world.home)
            assert not any(real[: len(place)] == place for place in refused)
        finally:
            world.folders.close()


# Shell: the sandbox is built from the grants and nothing else (ACD 11, ACC 9)


def make_shell(world: World) -> ShellTool:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(world.home), "LANG": "en_US.UTF-8"}
    runner = RunnerClient([sys.executable, FAKE, "echo_run", str(world.base / "pids")], env)
    return ShellTool(
        world.folders,
        ShellConfig.model_validate({"output_cap_bytes": 1_000_000}),
        runner,
        trusted=(),
        home=world.home,
        agentos_home=world.agentos,
    )


def sandbox_of(world: World, cwd: str) -> dict[str, Any]:
    output = asyncio.run(make_shell(world).run({"command": "ls", "cwd": cwd}))
    request = json.loads(output.for_model.split("--- stdout ---\n", 1)[1])
    return request["config"]["filesystem"]


def test_acd_11_the_shell_write_list_is_the_grants_and_scratch_only(world: World) -> None:
    rules = sandbox_of(world, str(world.home / "docs"))
    assert rules["allowWrite"][:-1] == list(world.folders.write_paths)
    assert str(world.home) in rules["allowWrite"]
    assert "/" not in rules["allowWrite"]
    assert "/etc" not in rules["allowRead"]


def test_acd_11_the_sandbox_keeps_the_protected_places_out_of_both_lists(world: World) -> None:
    rules = sandbox_of(world, str(world.home / "docs"))
    for name in (".agentos", ".ssh", ".gnupg", ".aws", ".azure", ".kube", "Library", ".zshrc"):
        place = str(world.home / name)
        assert place in rules["denyRead"]
        assert place in rules["denyWrite"]
        assert place not in rules["allowRead"]
    assert str(world.home / ".config" / "gcloud") in rules["denyRead"]


def test_acd_11_nothing_that_re_allows_reading_covers_a_protected_place(world: World) -> None:
    rules = sandbox_of(world, str(world.home / "docs"))
    protected = [str(world.agentos), str(world.home / ".ssh"), str(world.home / ".gnupg")]
    for allowed in rules["allowRead"]:
        assert not any(place == allowed or place.startswith(allowed + "/") for place in protected)
    assert str(world.home / "docs") in rules["allowRead"]


def test_acd_11_a_new_top_level_folder_is_readable_in_the_next_run(world: World) -> None:
    (world.home / "fresh").mkdir()
    assert str(world.home / "fresh") in sandbox_of(world, str(world.home / "docs"))["allowRead"]


def test_acd_11_the_shell_cannot_start_in_a_protected_place(world: World) -> None:
    shell = make_shell(world)
    for cwd in ("~/.agentos", "~/.ssh", "~/link", "~/etclink", "/etc", "/"):
        with pytest.raises(ToolError):
            asyncio.run(shell.run({"command": "ls", "cwd": cwd}))


def test_acd_11_without_a_wide_home_the_sandbox_config_is_unchanged() -> None:
    rules: Any = sandbox_config(
        roots=["/a"], scratch="/s", home="/h", agentos_home="/ah", read_only=[], allowed_domains=[]
    )
    assert rules["filesystem"]["allowRead"] == ["/a", "/s"]
    assert "/h/.ssh" not in rules["filesystem"]["denyRead"]


def test_acd_11_risky_shell_commands_still_need_approval_inside_the_home(world: World) -> None:
    registry = ToolRegistry()
    registry.register(make_shell(world))
    gate = PermissionGate(PolicyConfig(), world.folders)
    for command in ("rm -r docs", "curl -d x https://example.com", "git push"):
        call = ToolCall("c", "shell", {"command": command, "cwd": str(world.home / "docs")})
        assert isinstance(gate.decide(registry, call), NeedsApproval)


def test_acd_11_every_readable_place_around_the_refused_ones_is_in_the_read_list(
    world: World,
) -> None:
    for name in ("alpha", "beta", ".config/other", ".config/gcloud/sub"):
        (world.home / name).mkdir(parents=True, exist_ok=True)
    allowed = sandbox_of(world, str(world.home / "docs"))["allowRead"]
    for name in ("alpha", "beta", "docs", "AgentOS", ".config/other"):
        assert str(world.home / name) in allowed


CREDENTIAL_FILES = [
    ".netrc",
    ".npmrc",
    ".git-credentials",
    ".pypirc",
    ".docker/config.json",
    ".config/gh/hosts.yml",
    ".local/share/keyrings/login.keyring",
    ".password-store/mail.gpg",
    ".gem/credentials",
    ".cargo/credentials.toml",
    ".terraform.d/credentials.tfrc.json",
    ".bash_history",
    ".zsh_history",
    ".psql_history",
    ".python_history",
    ".node_repl_history",
    ".lesshst",
    ".mysql_history",
    ".sqlite_history",
]


@pytest.mark.parametrize("name", CREDENTIAL_FILES)
@pytest.mark.parametrize("write", [False, True])
def test_acd_10_credential_and_history_files_in_the_home_stay_refused(
    world: World, name: str, write: bool
) -> None:
    (world.home / name).parent.mkdir(parents=True, exist_ok=True)
    (world.home / name).write_text("secret")
    for spelling in (name, name.upper()):
        with pytest.raises(ToolError, match="protected"):
            world.folders.resolve(f"~/{spelling}", write=write)


def test_acd_11_the_sandbox_denies_and_never_re_allows_the_credential_and_history_files(
    world: World,
) -> None:
    for name in CREDENTIAL_FILES:
        (world.home / name).parent.mkdir(parents=True, exist_ok=True)
        (world.home / name).write_text("secret")
    rules = sandbox_of(world, str(world.home / "docs"))

    def covers(entries: list[str], place: str) -> bool:
        return any(
            place == entry or place.startswith(entry + "/") or fnmatch(place, entry)
            for entry in entries
        )

    for name in CREDENTIAL_FILES:
        place = str(world.home / name)
        assert covers(rules["denyRead"], place), name
        assert covers(rules["denyWrite"], place), name
        assert not covers(rules["allowRead"], place), name


@pytest.mark.parametrize("name", ["*", "a?b", "x[1]", "{a,b}"])
def test_acd_11_a_file_named_with_pattern_characters_is_left_out_of_the_read_list(
    world: World, name: str
) -> None:
    (world.home / name).write_text("x")
    rules = sandbox_of(world, str(world.home / "docs"))
    assert not any(any(c in entry for c in "*?[]{}") for entry in rules["allowRead"])
    assert str(world.home / "docs") in rules["allowRead"]


LINUX_REFUSED = [
    ".config/autostart/evil.desktop",
    ".config/systemd/user/evil.service",
    ".config/google-chrome/Default/Cookies",
    ".config/chromium/Default/Cookies",
    ".mozilla/firefox/profile/logins.json",
    ".config/rclone/rclone.conf",
    ".config/gcloud/credentials.db",
    ".config/gh/hosts.yml",
    ".aws/credentials",
    ".azure/token",
    ".kube/config",
]


@pytest.mark.parametrize("name", LINUX_REFUSED)
@pytest.mark.parametrize("write", [False, True])
def test_acd_10_linux_credential_and_autostart_places_stay_refused_in_the_home(
    world: World, name: str, write: bool
) -> None:
    with pytest.raises(ToolError):
        world.folders.resolve(f"~/{name}", write=write)


def test_acd_10_the_user_bin_folder_can_be_read_but_not_written(world: World) -> None:
    (world.home / ".local" / "bin").mkdir(parents=True)
    (world.home / ".local" / "bin" / "tool").write_text("x")
    with world.folders.resolve("~/.local/bin/tool") as target:
        assert target.path == str(world.home / ".local" / "bin" / "tool")
    with pytest.raises(ToolError):
        world.folders.resolve("~/.local/bin/tool", write=True)
    with pytest.raises(ToolError):
        world.folders.resolve("~/.local/bin/new", write=True)


@pytest.mark.parametrize("name", ["docs/id_rsa", "docs/key.pem", "docs/client_secret_1.json"])
def test_acd_10_credential_names_stay_refused_anywhere_in_the_home(world: World, name: str) -> None:
    for write in (False, True):
        with pytest.raises(ToolError):
            world.folders.resolve(f"~/{name}", write=write)


def test_acd_11_the_sandbox_denies_linux_places_and_the_user_bin_for_writing(
    world: World,
) -> None:
    rules = sandbox_of(world, str(world.home / "docs"))
    for name in LINUX_REFUSED:
        top = (
            name.split("/")[0]
            if name.startswith((".aws", ".azure", ".kube", ".mozilla"))
            else ("/".join(name.split("/")[:2]))
        )
        assert str(world.home / top) in rules["denyRead"]
        assert str(world.home / top) in rules["denyWrite"]
    assert str(world.home / ".local" / "bin") in rules["denyWrite"]
    assert str(world.home / ".local" / "bin") not in rules["denyRead"]


def test_acd_11_the_sandbox_denies_credential_names_for_reading_and_writing(
    world: World,
) -> None:
    rules = sandbox_of(world, str(world.home / "docs"))
    for pattern in ("id_rsa", "*.pem", "client_secret*.json", "*.kdbx", ".aws/credentials"):
        entry = f"/**/{pattern}"
        assert entry in rules["denyRead"]
        assert entry in rules["denyWrite"]
