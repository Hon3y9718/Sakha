"""Acceptance tests that no tool can reach the AgentOS home (PLAN CFGX 4)."""

import asyncio
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agentos.core.config import ShellConfig
from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import Tool, ToolError
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerClient
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.shell import ShellTool, sandbox_config
from agentos.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")
CONFIG = 'model = "openai:gpt-test"\n'


@dataclass(frozen=True)
class World:
    home: Path
    agentos: Path
    folders: AllowedFolders
    shell: ShellTool

    @property
    def config(self) -> Path:
        return self.agentos / "config.toml"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    base = tmp_path.resolve()
    home, agentos = base / "home", base / "home" / ".agentos"
    agentos.mkdir(parents=True)
    (agentos / "config.toml").write_text(CONFIG)
    (agentos / "notes.txt").write_text("secret")
    (home / "link").symlink_to(agentos)
    # the whole home folder is hand-edited into [files] allowed, so it covers the AgentOS home
    folders = AllowedFolders([home], home, agentos)
    runner = RunnerClient([sys.executable, FAKE, "echo_run", str(base / "pids")], {"PATH": "/bin"})
    shell = ShellTool(
        folders,
        ShellConfig.model_validate({"trusted": ["touch"]}),
        runner,
        trusted=(("touch",),),
        home=home,
        agentos_home=agentos,
    )
    yield World(home, agentos, folders, shell)
    folders.close()


def spellings(world: World, name: str) -> list[str]:
    return [
        f"{world.agentos}/{name}",
        f"{world.home}/.agentos/{name}",
        f"{world.home}/link/{name}",
        f"~/.agentos/{name}",
        f".agentos/{name}",
    ]


def test_cfgx_4_a_file_tool_never_reads_lists_or_searches_the_agentos_home(world: World) -> None:
    for path in spellings(world, "config.toml"):
        with pytest.raises(ToolError):
            asyncio.run(ReadFileTool(world.folders, 10000).run({"path": path}))
    for path in [str(world.agentos), f"{world.home}/link", "~/.agentos", ".agentos"]:
        with pytest.raises(ToolError):
            asyncio.run(ListDirTool(world.folders).run({"path": path}))
        with pytest.raises(ToolError):
            asyncio.run(GlobTool(world.folders).run({"pattern": "*", "path": path}))
        with pytest.raises(ToolError):
            asyncio.run(SearchTool(world.folders, 10000).run({"text": "model", "path": path}))


def test_cfgx_4_a_search_from_the_home_folder_never_shows_the_agentos_home(world: World) -> None:
    (world.home / "visible.txt").write_text("model")
    found = asyncio.run(SearchTool(world.folders, 10000).run({"text": "model", "path": "~"}))
    assert "visible.txt" in found.for_model
    assert "gpt-test" not in found.for_model
    listing = asyncio.run(GlobTool(world.folders).run({"pattern": "**/*", "path": "~"}))
    assert ".agentos" not in listing.for_model
    assert "config.toml" not in listing.for_model


def test_cfgx_4_no_write_edit_or_delete_changes_the_agentos_home(world: World) -> None:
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
    assert sorted(p.name for p in world.agentos.iterdir()) == ["config.toml", "notes.txt"]


def test_cfgx_4_the_shell_cannot_run_in_the_agentos_home(world: World) -> None:
    for cwd in [str(world.agentos), f"{world.home}/link", "~/.agentos", ".agentos"]:
        with pytest.raises(ToolError):
            asyncio.run(world.shell.run({"command": "touch config.toml", "cwd": cwd}))
    assert world.config.read_text() == CONFIG


def test_cfgx_4_the_shell_sandbox_hides_and_protects_the_agentos_home_inside_an_allowed_folder(
    world: World,
) -> None:
    rules: Any = sandbox_config(
        roots=[str(world.home)],
        scratch="/s",
        home=str(world.home),
        agentos_home=str(world.agentos),
        read_only=[],
        allowed_domains=[],
    )
    assert str(world.agentos) in rules["filesystem"]["denyRead"]
    assert str(world.agentos) in rules["filesystem"]["denyWrite"]


def test_cfgx_4_a_hand_edited_allowed_folder_inside_the_agentos_home_does_not_start(
    world: World,
) -> None:
    with pytest.raises(ToolError):
        AllowedFolders([world.agentos], world.home, world.agentos)
    with pytest.raises(ToolError):
        AllowedFolders([world.home / "link"], world.home, world.agentos)
