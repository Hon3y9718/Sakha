"""Acceptance tests that no tool can reach the Sakha home (PLAN CFGX 4)."""

import asyncio
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from sakha.core.config import ShellConfig
from sakha.core.jsonvalue import JsonObject
from sakha.core.tools import Tool, ToolError
from sakha.tools.files import ListDirTool, ReadFileTool
from sakha.tools.folders import AllowedFolders
from sakha.tools.runner import RunnerClient
from sakha.tools.search import GlobTool, SearchTool
from sakha.tools.shell import ShellTool, sandbox_config
from sakha.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")
CONFIG = 'model = "openai:gpt-test"\n'


@dataclass(frozen=True)
class World:
    home: Path
    sakha: Path
    folders: AllowedFolders
    shell: ShellTool

    @property
    def config(self) -> Path:
        return self.sakha / "config.toml"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    base = tmp_path.resolve()
    home, sakha = base / "home", base / "home" / ".sakha"
    sakha.mkdir(parents=True)
    (sakha / "config.toml").write_text(CONFIG)
    (sakha / "notes.txt").write_text("secret")
    (home / "link").symlink_to(sakha)
    # the whole home folder is hand-edited into [files] allowed, so it covers the Sakha home
    folders = AllowedFolders([home], home, sakha)
    runner = RunnerClient([sys.executable, FAKE, "echo_run", str(base / "pids")], {"PATH": "/bin"})
    shell = ShellTool(
        folders,
        ShellConfig.model_validate({"trusted": ["touch"]}),
        runner,
        trusted=(("touch",),),
        home=home,
        sakha_home=sakha,
    )
    yield World(home, sakha, folders, shell)
    folders.close()


def spellings(world: World, name: str) -> list[str]:
    return [
        f"{world.sakha}/{name}",
        f"{world.home}/.sakha/{name}",
        f"{world.home}/link/{name}",
        f"~/.sakha/{name}",
        f".sakha/{name}",
    ]


def test_cfgx_4_a_file_tool_never_reads_lists_or_searches_the_sakha_home(world: World) -> None:
    for path in spellings(world, "config.toml"):
        with pytest.raises(ToolError):
            asyncio.run(ReadFileTool(world.folders, 10000).run({"path": path}))
    for path in [str(world.sakha), f"{world.home}/link", "~/.sakha", ".sakha"]:
        with pytest.raises(ToolError):
            asyncio.run(ListDirTool(world.folders).run({"path": path}))
        with pytest.raises(ToolError):
            asyncio.run(GlobTool(world.folders).run({"pattern": "*", "path": path}))
        with pytest.raises(ToolError):
            asyncio.run(SearchTool(world.folders, 10000).run({"text": "model", "path": path}))


def test_cfgx_4_a_search_from_the_home_folder_never_shows_the_sakha_home(world: World) -> None:
    (world.home / "visible.txt").write_text("model")
    found = asyncio.run(SearchTool(world.folders, 10000).run({"text": "model", "path": "~"}))
    assert "visible.txt" in found.for_model
    assert "gpt-test" not in found.for_model
    listing = asyncio.run(GlobTool(world.folders).run({"pattern": "**/*", "path": "~"}))
    assert ".sakha" not in listing.for_model
    assert "config.toml" not in listing.for_model


def test_cfgx_4_no_write_edit_or_delete_changes_the_sakha_home(world: World) -> None:
    for name in ("config.toml", "created.toml"):
        for path in spellings(world, name):
            tools: list[tuple[Tool, JsonObject]] = [
                (WriteFileTool(world.folders), {"path": path, "content": "x", "overwrite": True}),
                (EditFileTool(world.folders, 10000), {"path": path, "old": "model", "new": "x"}),
                (DeleteFileTool(world.folders, lambda _: None), {"path": path}),
            ]
            for tool, args in tools:
                with pytest.raises(ToolError):
                    asyncio.run(tool.run(args))
    assert world.config.read_text() == CONFIG
    assert sorted(p.name for p in world.sakha.iterdir()) == ["config.toml", "notes.txt"]


def test_cfgx_4_the_shell_cannot_run_in_the_sakha_home(world: World) -> None:
    for cwd in [str(world.sakha), f"{world.home}/link", "~/.sakha", ".sakha"]:
        with pytest.raises(ToolError):
            asyncio.run(world.shell.run({"command": "touch config.toml", "cwd": cwd}))
    assert world.config.read_text() == CONFIG


def test_cfgx_4_the_shell_sandbox_hides_and_protects_the_sakha_home_inside_an_allowed_folder(
    world: World,
) -> None:
    rules: Any = sandbox_config(
        roots=[str(world.home)],
        scratch="/s",
        home=str(world.home),
        sakha_home=str(world.sakha),
        read_only=[],
        allowed_domains=[],
    )
    assert str(world.sakha) in rules["filesystem"]["denyRead"]
    assert str(world.sakha) in rules["filesystem"]["denyWrite"]


def test_cfgx_4_a_hand_edited_allowed_folder_inside_the_sakha_home_does_not_start(
    world: World,
) -> None:
    with pytest.raises(ToolError):
        AllowedFolders([world.sakha], world.home, world.sakha)
    with pytest.raises(ToolError):
        AllowedFolders([world.home / "link"], world.home, world.sakha)
