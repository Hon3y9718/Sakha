"""Acceptance tests for `[access] scope` on the server (docs/PLAN.md, ACD 9 to 11)."""

import sys
from pathlib import Path

import pytest

from agentos.cli.errors import StartupError
from agentos.cli.home import prepare_home
from agentos.cli.runtime import Runtime, build_runtime
from agentos.core.config import ConfigError, parse_config
from agentos.core.gate import Allow, PermissionGate
from agentos.core.models import ToolCall
from agentos.core.secrets import Secret
from agentos.core.settings import entry, settable_names
from agentos.core.tools import ToolError, ToolRegistry
from agentos.tools.files import ReadFileTool
from tests.cli.test_runtime import FAKE_RUNNER, KEY, fixture
from tests.support.terminal import configured
from tests.support.transport import FixtureTransport

BASE = 'model = "openai:gpt-test"\n'


async def start(tmp_path: Path, extra: str = "", *, server: bool) -> Runtime:
    home = tmp_path / "home"
    prepare_home(home)
    return await build_runtime(
        parse_config(BASE + extra),
        home=home,
        user_home=tmp_path,
        key=Secret(KEY),
        transport=FixtureTransport(reply=fixture("openai")),
        trash=lambda _path: None,
        runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
        server=server,
    )


def reaches(runtime: Runtime, raw: str, *, write: bool = False) -> bool:
    try:
        runtime.folders.resolve(raw, write=write).close()
    except ToolError:
        return False
    return True


@pytest.mark.anyio
async def test_acd_10_the_server_default_reads_and_writes_the_whole_home_with_no_question(
    tmp_path: Path,
) -> None:
    (tmp_path / "projects").mkdir()
    runtime = await start(tmp_path, server=True)
    try:
        assert str(tmp_path.resolve()) in runtime.folders.write_paths
        assert reaches(runtime, "~/projects/a.txt", write=True)
        assert reaches(runtime, "~/AgentOS/a.txt", write=True)
        assert not any("scope" in notice for notice in runtime.notices)
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_the_workspace_stays_the_place_a_relative_path_starts_in(
    tmp_path: Path,
) -> None:
    runtime = await start(tmp_path, server=True)
    try:
        with runtime.folders.resolve("note.txt", write=True) as target:
            assert target.path == str(tmp_path.resolve() / "AgentOS" / "note.txt")
    finally:
        runtime.close()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "raw",
    [
        "~/.ssh/id",
        "~/.gnupg/x",
        "~/.aws/credentials",
        "~/.agentos/config.toml",
        "~/home/config.toml",
        "~/home/agentos.db",
        "~/.zshrc",
        "~/Library/x",
        "/etc/passwd",
        "/",
    ],
)
async def test_acd_10_inside_the_home_scope_the_agentos_home_and_credentials_stay_refused(
    tmp_path: Path, raw: str
) -> None:
    runtime = await start(tmp_path, server=True)
    try:
        assert not reaches(runtime, raw)
        assert not reaches(runtime, raw, write=True)
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_scope_workspace_narrows_to_the_workspace_and_listed_folders(
    tmp_path: Path,
) -> None:
    listed = tmp_path / "listed"
    listed.mkdir()
    (tmp_path / "other").mkdir()
    runtime = await start(
        tmp_path, f'[files]\nallowed = ["{listed}"]\n[access]\nscope = "workspace"\n', server=True
    )
    try:
        assert reaches(runtime, "~/AgentOS/a.txt", write=True)
        assert reaches(runtime, f"{listed}/a.txt", write=True)
        assert not reaches(runtime, "~/other/a.txt")
        assert str(tmp_path.resolve()) not in runtime.folders.paths
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_a_scope_list_allows_those_folders_and_not_the_whole_home(
    tmp_path: Path,
) -> None:
    (tmp_path / "projects").mkdir()
    (tmp_path / "other").mkdir()
    runtime = await start(tmp_path, '[access]\nscope = ["~/projects"]\n', server=True)
    try:
        assert reaches(runtime, "~/projects/a.txt", write=True)
        assert reaches(runtime, "~/AgentOS/a.txt", write=True)
        assert not reaches(runtime, "~/other/a.txt")
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_a_scope_list_cannot_name_the_agentos_home_or_a_credential_folder(
    tmp_path: Path,
) -> None:
    (tmp_path / ".ssh").mkdir()
    for bad in ("~/.ssh", "~/.agentos", "~", "/"):
        with pytest.raises(StartupError, match="scope"):
            await start(tmp_path, f'[access]\nscope = ["{bad}"]\n', server=True)


@pytest.mark.anyio
async def test_acd_10_in_local_mode_home_is_ignored_with_a_warning(tmp_path: Path) -> None:
    (tmp_path / "other").mkdir()
    runtime = await start(tmp_path, '[access]\nscope = "home"\n', server=False)
    try:
        assert not reaches(runtime, "~/other/a.txt")
        assert reaches(runtime, "~/AgentOS/a.txt", write=True)
        assert any("scope" in notice for notice in runtime.notices)
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_in_local_mode_with_no_scope_set_there_is_no_warning(tmp_path: Path) -> None:
    runtime = await start(tmp_path, server=False)
    try:
        assert not any("scope" in notice for notice in runtime.notices)
        assert str(tmp_path.resolve()) not in runtime.folders.paths
    finally:
        runtime.close()


def test_acd_10_an_unknown_scope_word_is_a_config_error() -> None:
    with pytest.raises(ConfigError):
        parse_config(BASE + '[access]\nscope = "everything"\n')


def test_acd_10_scope_cannot_be_set_by_config_set(tmp_path: Path) -> None:
    term = configured(tmp_path, BASE)
    for value in ('"home"', '"workspace"'):
        assert term.run("config", "set", "access.scope", value) != 0
    assert "scope" not in (term.agentos / "config.toml").read_text()


def test_acd_10_scope_is_not_a_setting_the_web_the_api_or_chat_may_change() -> None:
    assert entry("access.scope").read_only
    assert "access.scope" not in settable_names()


@pytest.mark.anyio
async def test_acd_9_the_home_scope_applies_before_any_refusal_for_a_missing_grant(
    tmp_path: Path,
) -> None:
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "a.txt").write_text("hi")
    runtime = await start(tmp_path, server=True)
    try:
        registry = ToolRegistry()
        registry.register(ReadFileTool(runtime.folders, 1000))
        gate = PermissionGate(parse_config(BASE).policy, runtime.folders)
        call = ToolCall("c", "read_file", {"path": str(tmp_path / "projects" / "a.txt")})
        assert isinstance(gate.decide(registry, call), Allow)
    finally:
        runtime.close()


@pytest.mark.anyio
@pytest.mark.parametrize("scope", ['"workspace"', '["~/projects"]'])
async def test_acd_10_a_narrowed_server_scope_does_not_add_the_default_read_folders(
    tmp_path: Path, scope: str
) -> None:
    (tmp_path / "projects").mkdir()
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Desktop" / "a.txt").write_text("x")
    runtime = await start(tmp_path, f"[access]\nscope = {scope}\n", server=True)
    try:
        assert not reaches(runtime, "~/Desktop/a.txt")
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_acd_10_every_folder_in_a_scope_list_is_granted_for_writing_not_just_reading(
    tmp_path: Path,
) -> None:
    (tmp_path / "projects").mkdir()
    runtime = await start(tmp_path, '[access]\nscope = ["~/projects"]\n', server=True)
    try:
        assert str(tmp_path.resolve() / "projects") in runtime.folders.write_paths
        assert runtime.folders.writable(str(tmp_path.resolve() / "projects" / "a.txt"))
    finally:
        runtime.close()
