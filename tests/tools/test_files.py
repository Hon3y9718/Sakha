"""Acceptance tests for list_dir and read_file (docs/PLAN.md, FILE 1-4, 8, 16-18)."""

import asyncio
import json
import os
import signal
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import Safe, ToolError, ToolRegistry
from agentos.tools.files import MAX_ENTRIES, ListDirTool, ReadFileTool
from agentos.tools.folders import AllowedFolders

CAP = 100  # a small read limit so the tests can cross it


@dataclass(frozen=True)
class World:
    base: Path
    work: Path
    outside: Path


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(base, base / "work", base / "outside")
    for folder in ("sub", "empty", "mixed", ".ssh", ".git", ".agentos", ".agentos-quarantine"):
        (w.work / folder).mkdir(parents=True)
    w.outside.mkdir()
    (w.outside / "secret.txt").write_text("SECRET")
    text = {
        "a.txt": "hello\n",
        "sub/b.txt": "B",
        ".env": "KEY=1",
        ".git/config": "[core]",
        ".git/HEAD": "ref",
        ".agentos/config.toml": "x",
        "exact.txt": "x" * CAP,
        "over.txt": "x" * (CAP + 1),
        "mixed/a.txt": "",
    }
    for name, content in text.items():
        (w.work / name).write_text(content)
    (w.work / "mixed" / "d").mkdir()
    (w.work / "mixed" / "l").symlink_to(w.outside / "secret.txt")
    (w.work / "mixed" / "o").symlink_to(w.outside)
    os.mkfifo(w.work / "mixed" / "p")
    (w.work / "fifo").symlink_to("mixed/p")
    os.mkfifo(w.work / "pipe")
    (w.work / "bin.dat").write_bytes(b"ab\x00cd")
    (w.work / "latin.txt").write_bytes(b"caf\xe9")
    (w.work / "out_file_link").symlink_to(w.outside / "secret.txt")
    return w


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    allowed = AllowedFolders([world.work], home=world.base, agentos_home=world.work / ".agentos")
    yield allowed
    allowed.close()


def list_dir(folders: AllowedFolders, path: str) -> str:
    return asyncio.run(ListDirTool(folders).run({"path": path})).for_model


def read_file(folders: AllowedFolders, **args: str | bool) -> str:
    payload: JsonObject = {key: value for key, value in args.items()}
    return asyncio.run(ReadFileTool(folders, CAP).run(payload)).for_model


# FILE 8


def test_file_8_list_dir_shows_sorted_names_and_types_and_never_follows_symlinks(
    folders: AllowedFolders,
) -> None:
    assert list_dir(folders, "mixed").splitlines() == [
        "file\ta.txt",
        "dir\td",
        "symlink\tl",
        "symlink\to",
        "other\tp",
    ]


def test_file_8_an_empty_folder_says_so(folders: AllowedFolders) -> None:
    assert list_dir(folders, "empty") == "(empty folder)"


def test_file_8_a_name_with_a_control_character_is_one_escaped_line(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "empty" / "a\nb").write_text("")
    assert list_dir(folders, "empty") == "file\ta\\u000ab"


@pytest.mark.parametrize(
    "path", ["a.txt", "nothing_here", "../outside", ".ssh", ".env", ".agentos", "sub/../sub"]
)
def test_file_8_list_dir_refuses_what_is_not_a_listable_allowed_folder(
    path: str, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        list_dir(folders, path)


# FILE 17


def test_file_17_list_dir_leaves_protected_entries_out(folders: AllowedFolders) -> None:
    names = [line.split("\t")[1] for line in list_dir(folders, ".").splitlines()]
    assert names == [
        ".git",
        "a.txt",
        "bin.dat",
        "empty",
        "exact.txt",
        "fifo",
        "latin.txt",
        "mixed",
        "out_file_link",
        "over.txt",
        "pipe",
        "sub",
    ]
    assert list_dir(folders, ".git") == "file\tHEAD"


def test_file_17_more_than_the_limit_is_cut_with_a_marker(
    world: World, folders: AllowedFolders
) -> None:
    for number in range(MAX_ENTRIES + 2):
        (world.work / "empty" / f"f{number:05d}").write_text("")
    lines = list_dir(folders, "empty").splitlines()
    assert len(lines) == MAX_ENTRIES + 1
    assert lines[0] == "file\tf00000"
    assert lines[MAX_ENTRIES - 1] == f"file\tf{MAX_ENTRIES - 1:05d}"
    assert lines[-1] == "... and 2 more"


def test_file_17_exactly_the_limit_has_no_marker(world: World, folders: AllowedFolders) -> None:
    for number in range(MAX_ENTRIES):
        (world.work / "empty" / f"f{number:05d}").write_text("")
    assert len(list_dir(folders, "empty").splitlines()) == MAX_ENTRIES
    assert "more" not in list_dir(folders, "empty")


def test_file_8_the_audit_text_of_list_dir_is_the_listing(folders: AllowedFolders) -> None:
    output = asyncio.run(ListDirTool(folders).run({"path": "mixed"}))
    assert output.for_audit == output.for_model


# FILE 4


def test_file_4_read_file_returns_the_text_and_the_audit_text_has_no_contents(
    world: World, folders: AllowedFolders
) -> None:
    output = asyncio.run(ReadFileTool(folders, CAP).run({"path": "a.txt"}))
    assert output.for_model == "hello\n"
    assert output.for_audit == f"read 6 bytes from {world.work / 'a.txt'}"


def test_file_4_a_file_over_the_limit_is_refused_with_its_size_but_the_limit_itself_is_fine(
    folders: AllowedFolders,
) -> None:
    assert read_file(folders, path="exact.txt") == "x" * CAP
    with pytest.raises(ToolError, match=rf"{CAP + 1}.*{CAP}"):
        read_file(folders, path="over.txt")


def test_file_4_binary_is_refused_unless_allowed_and_then_it_is_lossy_text(
    folders: AllowedFolders,
) -> None:
    for name in ("bin.dat", "latin.txt"):
        with pytest.raises(ToolError, match="allow_binary"):
            read_file(folders, path=name)
    assert read_file(folders, path="latin.txt", allow_binary=True) == "caf�"
    assert read_file(folders, path="bin.dat", allow_binary=True) == "ab\x00cd"
    with pytest.raises(ToolError):
        read_file(folders, path="over.txt", allow_binary=True)


# FILE 16


class Hung(Exception):
    pass


def refuse_within_seconds(action: Callable[[], object]) -> None:
    def give_up(signum: int, frame: object) -> None:
        raise Hung

    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(5)
    try:
        with pytest.raises(ToolError):
            action()
    finally:
        signal.alarm(0)


@pytest.mark.parametrize("path", ["pipe", "sub", "."])
def test_file_16_only_regular_files_are_read_and_a_pipe_never_blocks(
    path: str, folders: AllowedFolders
) -> None:
    refuse_within_seconds(lambda: read_file(folders, path=path))


def test_file_16_list_dir_on_a_pipe_never_blocks(folders: AllowedFolders) -> None:
    refuse_within_seconds(lambda: list_dir(folders, "pipe"))


# FILE 1, 2, 3 through the tool


@pytest.mark.parametrize(
    "path",
    ["nothing_here", "../outside/secret.txt", "out_file_link", "fifo", ".env", ".git/config"],
)
def test_file_3_read_file_refuses_outside_symlinked_missing_and_protected_files(
    path: str, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError) as caught:
        read_file(folders, path=path)
    assert "SECRET" not in str(caught.value)
    assert "KEY=1" not in str(caught.value)


# FILE 18


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"path": 1},
        {"path": None},
        {"path": ["a.txt"]},
        {"path": "a.txt", "allow_binary": "yes"},
    ],
)
def test_file_18_bad_arguments_give_a_tool_error_the_model_can_read(
    args: JsonObject, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        asyncio.run(ReadFileTool(folders, CAP).run(args))


@pytest.mark.parametrize("args", [{}, {"path": 1}, {"path": None}])
def test_file_18_list_dir_needs_a_text_path(args: JsonObject, folders: AllowedFolders) -> None:
    with pytest.raises(ToolError):
        asyncio.run(ListDirTool(folders).run(args))


def test_file_18_both_tools_are_safe_describe_themselves_and_register(
    folders: AllowedFolders,
) -> None:
    tools = (ListDirTool(folders), ReadFileTool(folders, CAP))
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
        assert tool.assess({"path": "../x"}) == Safe()
        assert "somewhere/x.txt" in tool.describe({"path": "somewhere/x.txt"})
        assert tool.input_schema["required"] == ["path"]
    assert {spec.name for spec in registry.specs()} == {"list_dir", "read_file"}


def argument_types(tool: ListDirTool | ReadFileTool) -> dict[str, str]:
    schema = json.loads(json.dumps(tool.input_schema))
    return {"": schema["type"]} | {k: v["type"] for k, v in schema["properties"].items()}


def test_file_18_the_schemas_tell_the_model_the_types_of_the_arguments(
    folders: AllowedFolders,
) -> None:
    assert argument_types(ListDirTool(folders)) == {"": "object", "path": "string"}
    assert argument_types(ReadFileTool(folders, CAP)) == {
        "": "object",
        "path": "string",
        "allow_binary": "boolean",
    }
