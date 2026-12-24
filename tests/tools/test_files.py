"""Acceptance tests for list_dir and read_file (docs/PLAN.md, FILE 1-4, 8, 16-18)."""

import asyncio
import os
import re
import signal
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import Safe, ToolError, ToolRegistry
from agentos.tools.files import MAX_ENTRIES, ListDirTool, ReadFileTool, read_head
from agentos.tools.folders import AllowedFolders
from tests.support.schema import argument_types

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


def test_file_18_the_schemas_tell_the_model_the_types_of_the_arguments(
    folders: AllowedFolders,
) -> None:
    assert argument_types(ListDirTool(folders)) == {"": "object", "path": "string"}
    assert argument_types(ReadFileTool(folders, CAP)) == {
        "": "object",
        "path": "string",
        "allow_binary": "boolean",
        "start_line": "integer",
        "lines": "integer",
    }


# CODE 7

NUMBERED = "".join(f"line {n}\n" for n in range(1, 11))  # 10 short lines
ROWS = "".join(f"row {n:03}\n" for n in range(50))  # 400 bytes, well over the read limit


def read_part(folders: AllowedFolders, **args: str | int | bool | None) -> str:
    payload: JsonObject = {key: value for key, value in args.items()}
    return asyncio.run(ReadFileTool(folders, CAP).run(payload)).for_model


def put(world: World, name: str, content: str) -> None:
    (world.work / name).write_text(content)


def test_code_7_a_range_gives_those_lines_and_says_which_and_how_many_there_are(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    assert read_part(folders, path="n.txt", start_line=3, lines=2) == (
        "lines 3-4 of 10\nline 3\nline 4\n"
    )


def test_code_7_lines_alone_start_at_the_first_line_and_start_alone_runs_to_the_end(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    assert read_part(folders, path="n.txt", lines=1) == "lines 1-1 of 10\nline 1\n"
    assert read_part(folders, path="n.txt", start_line=9) == "lines 9-10 of 10\nline 9\nline 10\n"


def test_code_7_asking_for_more_lines_than_there_are_gives_up_to_the_end(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", "a\nb")
    assert read_part(folders, path="n.txt", start_line=2, lines=50) == "lines 2-2 of 2\nb"


@pytest.mark.parametrize("bad", [0, -1, 1.5, "2", True])
@pytest.mark.parametrize("name", ["start_line", "lines"])
def test_code_7_a_bad_start_or_count_is_an_error_the_model_can_correct(
    name: str, bad: float | str | bool, world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    args: JsonObject = {"path": "n.txt", name: bad}
    with pytest.raises(ToolError, match=name):
        asyncio.run(ReadFileTool(folders, CAP).run(args))


def test_code_7_a_start_past_the_end_says_how_many_lines_there_are(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    put(world, "empty.txt", "")
    with pytest.raises(ToolError, match="10 lines"):
        read_part(folders, path="n.txt", start_line=11)
    with pytest.raises(ToolError, match="0 lines"):
        read_part(folders, path="empty.txt", start_line=1)


def test_code_7_a_file_over_the_limit_can_be_read_in_parts(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "big.txt", ROWS)
    out = read_part(folders, path="big.txt", start_line=10, lines=5)
    assert out == "lines 10-14 of 50\n" + "".join(f"row {n:03}\n" for n in range(9, 14))


def test_code_7_lines_that_do_not_fit_are_cut_whole_and_the_result_says_where_to_go_on(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "big.txt", ROWS)
    header, _, body = read_part(folders, path="big.txt", start_line=1).partition("\n")
    assert body == "".join(f"row {n:03}\n" for n in range(12))
    assert len(body.encode()) <= CAP
    assert header.startswith("lines 1-12 of 50")
    assert "start_line 13" in header


def test_code_7_one_line_longer_than_the_limit_is_an_error_not_an_empty_answer(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "long.txt", "ok\n" + "x" * (CAP + 1) + "\nend\n")
    with pytest.raises(ToolError, match="line 2"):
        read_part(folders, path="long.txt", start_line=2, lines=1)
    assert read_part(folders, path="long.txt", start_line=3) == "lines 3-3 of 3\nend\n"


def test_code_7_a_file_too_long_to_scan_gives_a_lower_bound_for_the_total(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    tool = ReadFileTool(folders, CAP, max_scan_bytes=40)
    out = asyncio.run(tool.run({"path": "n.txt", "start_line": 2, "lines": 2})).for_model
    assert out == "lines 2-3 of at least 5\nline 2\nline 3\n"
    with pytest.raises(ToolError, match="scan"):
        asyncio.run(tool.run({"path": "n.txt", "start_line": 9}))


def test_code_7_a_file_exactly_as_long_as_the_scan_limit_still_gets_its_exact_total(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    tool = ReadFileTool(folders, CAP, max_scan_bytes=len(NUMBERED))
    out = asyncio.run(tool.run({"path": "n.txt", "start_line": 10})).for_model
    assert out == "lines 10-10 of 10\nline 10\n"


def test_code_7_a_scan_that_stops_inside_a_line_does_not_give_half_a_line(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "wide.txt", "b" * 70000)
    tool = ReadFileTool(folders, 200_000, max_scan_bytes=66000)
    with pytest.raises(ToolError, match="scan"):
        asyncio.run(tool.run({"path": "wide.txt", "start_line": 1}))


def test_code_7_lines_that_exactly_fill_the_limit_are_all_given(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "ten.txt", "123456789\n" * 20)
    header, _, body = read_part(folders, path="ten.txt", start_line=1).partition("\n")
    assert len(body) == CAP
    assert header == "lines 1-10 of 20 (stopped at the read limit; continue at start_line 11)"


def test_code_7_a_range_still_refuses_binary_unless_allowed(folders: AllowedFolders) -> None:
    with pytest.raises(ToolError, match="allow_binary"):
        read_part(folders, path="latin.txt", start_line=1)
    assert read_part(folders, path="latin.txt", start_line=1, allow_binary=True) == (
        "lines 1-1 of 1\ncaf�"
    )


@pytest.mark.parametrize("path", ["nothing_here", "out_file_link", "fifo", ".env", "pipe"])
def test_code_7_a_range_keeps_every_limit_of_a_plain_read(
    path: str, folders: AllowedFolders
) -> None:
    refuse_within_seconds(lambda: read_part(folders, path=path, start_line=1))


def test_code_7_the_audit_text_names_the_range_and_not_the_contents(
    world: World, folders: AllowedFolders
) -> None:
    put(world, "n.txt", NUMBERED)
    tool = ReadFileTool(folders, CAP)
    out = asyncio.run(tool.run({"path": "n.txt", "start_line": 2, "lines": 1}))
    assert out.for_audit == f"read lines 2-2 of 10 from {world.work / 'n.txt'}"


_TEXT = st.text(alphabet=st.characters(codec="utf-8", exclude_categories=("Cc", "Cs")), max_size=20)


@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(_TEXT, max_size=40), count=st.integers(1, 12), ending=st.booleans())
def test_code_7_reading_in_consecutive_parts_gives_back_exactly_the_file(
    rows: list[str], count: int, ending: bool, world: World, folders: AllowedFolders
) -> None:
    content = "\n".join(rows) + ("\n" if ending and rows else "")
    (world.work / "p.txt").write_bytes(content.encode())
    total = len(content.encode().splitlines(keepends=True))
    got = ""
    start = 1
    while start <= total:
        out = read_part(folders, path="p.txt", start_line=start, lines=count)
        header, _, body = out.partition("\n")
        match = re.match(r"lines (\d+)-(\d+) of (\d+)", header)
        assert match is not None
        assert int(match[1]) == start
        assert int(match[3]) == total
        got += body
        start = int(match[2]) + 1
    assert got == content


def test_code_8_read_head_returns_only_the_first_bytes_of_a_big_file(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "big.txt").write_bytes(b"0123456789")
    folders = AllowedFolders([tmp_path / "work"], tmp_path, tmp_path / "home")
    try:
        with folders.resolve("big.txt") as target:
            assert read_head(target, 4) == b"0123"
    finally:
        folders.close()
