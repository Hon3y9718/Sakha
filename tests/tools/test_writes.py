"""Acceptance tests for write_file, delete_file, edit_file (PLAN: GATE 7-8, FILE 5-25, CODE 1-3)."""

import asyncio
import contextlib
import hashlib
import os
import resource
import signal
import stat
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.config import PolicyConfig
from agentos.core.gate import Allow, GateDecision, NeedsApproval, PermissionGate
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.tools import Risky, Safe, ToolError, ToolOutput, ToolRegistry
from agentos.tools.folders import AllowedFolders
from agentos.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool, quarantine
from tests.support.schema import argument_types


@dataclass(frozen=True)
class World:
    base: Path
    work: Path
    outside: Path
    bin: Path  # where the stand-in Trash puts what it is given


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(base, base / "work", base / "outside", base / "bin")
    for folder in ("sub", ".ssh", ".agentos-quarantine/old/x"):
        (w.work / folder).mkdir(parents=True)
    w.outside.mkdir()
    w.bin.mkdir()
    (w.outside / "secret.txt").write_text("SECRET")
    for name, text in {
        "a.txt": "old",
        "sub/b.txt": "B",
        ".env": "KEY=1",
        "run.sh": "#!/bin/sh",
    }.items():
        (w.work / name).write_text(text)
    (w.work / "run.sh").chmod(0o755)
    (w.work / ".agentos-quarantine" / "old" / "x" / "y").write_text("kept")
    (w.work / "out_link").symlink_to(w.outside)
    (w.work / "out_file_link").symlink_to(w.outside / "secret.txt")
    (w.work / "sub_link").symlink_to("sub")
    return w


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    allowed = AllowedFolders([world.work], home=world.base, agentos_home=world.work / ".agentos")
    yield allowed
    allowed.close()


class StandInTrash:
    """What the real Trash does for a test: takes a path, or fails, and remembers each call."""

    def __init__(self, bin_folder: Path, fails: bool = False) -> None:
        self._bin = bin_folder
        self._fails = fails
        self.calls: list[str] = []

    def __call__(self, path: str) -> None:
        self.calls.append(path)
        if self._fails:
            raise OSError("the Trash is unavailable")
        os.rename(path, self._bin / f"{len(self.calls)}-{Path(path).name}")


def run(tool: WriteFileTool | DeleteFileTool | EditFileTool, args: JsonObject) -> ToolOutput:
    return asyncio.run(tool.run(args))


def contents(path: Path) -> str:
    return path.read_text()


# GATE 7 and 8


def decide(tool: WriteFileTool | DeleteFileTool | EditFileTool, args: JsonObject) -> GateDecision:
    registry = ToolRegistry()
    registry.register(tool)
    return PermissionGate(PolicyConfig()).decide(registry, ToolCall("c1", tool.name, args))


@pytest.mark.parametrize(
    ("extra", "asks"),
    [
        ({}, False),
        ({"overwrite": False}, False),
        ({"overwrite": True}, True),
        ({"overwrite": "false"}, True),
        ({"overwrite": 0}, True),
        ({"overwrite": None}, True),
    ],
)
def test_gate_7_a_write_asks_only_when_overwrite_is_set(
    extra: JsonObject, asks: bool, folders: AllowedFolders
) -> None:
    decision = decide(WriteFileTool(folders), {"path": "n.txt", "content": "x", **extra})
    assert isinstance(decision, NeedsApproval) if asks else isinstance(decision, Allow)


@pytest.mark.parametrize("args", [{"path": "a.txt"}, {}, {"path": 5}, {"path": "../x"}])
def test_gate_8_a_delete_always_asks(
    args: JsonObject, world: World, folders: AllowedFolders
) -> None:
    decision = decide(DeleteFileTool(folders, StandInTrash(world.bin)), args)
    assert isinstance(decision, NeedsApproval)


# FILE 20 and 5


def test_file_20_a_new_file_is_created_private_and_reported(
    world: World, folders: AllowedFolders
) -> None:
    output = run(WriteFileTool(folders), {"path": "new.txt", "content": "héllo"})
    created = world.work / "new.txt"
    assert contents(created) == "héllo"
    assert stat.S_IMODE(created.stat().st_mode) == 0o600
    assert output.for_model == f"wrote 6 bytes to {created}"
    assert output.for_audit == output.for_model


def test_file_5_a_file_that_appears_after_assessment_is_never_overwritten(
    world: World, folders: AllowedFolders
) -> None:
    tool = WriteFileTool(folders)
    args: JsonObject = {"path": "late.txt", "content": "new"}
    assert tool.assess(args) == Safe()
    (world.work / "late.txt").write_text("theirs")
    with pytest.raises(ToolError, match="overwrite"):
        run(tool, args)
    assert contents(world.work / "late.txt") == "theirs"


# FILE 21


def test_file_21_an_overwrite_replaces_the_file_keeps_its_permissions_and_leaves_nothing_behind(
    world: World, folders: AllowedFolders
) -> None:
    tool = WriteFileTool(folders)
    run(tool, {"path": "run.sh", "content": "echo new", "overwrite": True})
    assert contents(world.work / "run.sh") == "echo new"
    assert stat.S_IMODE((world.work / "run.sh").stat().st_mode) == 0o755
    run(tool, {"path": "fresh.txt", "content": "x", "overwrite": True})
    assert stat.S_IMODE((world.work / "fresh.txt").stat().st_mode) == 0o600
    assert sorted(p.name for p in world.work.iterdir() if p.name.startswith(".agentos-tmp")) == []


def test_file_21_a_failed_overwrite_leaves_the_old_file_as_it_was(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "sub").chmod(0o500)  # no new files can be made here
    try:
        with pytest.raises(ToolError):
            run(WriteFileTool(folders), {"path": "sub/b.txt", "content": "X", "overwrite": True})
    finally:
        (world.work / "sub").chmod(0o700)
    assert contents(world.work / "sub" / "b.txt") == "B"
    assert [p.name for p in (world.work / "sub").iterdir()] == ["b.txt"]


@pytest.mark.parametrize("overwrite", [False, True])
def test_file_21_a_symlink_swapped_in_after_assessment_is_never_written_through(
    overwrite: bool, world: World, folders: AllowedFolders
) -> None:
    tool = WriteFileTool(folders)
    args: JsonObject = {"path": "a.txt", "content": "X", "overwrite": overwrite}
    tool.assess(args)
    (world.work / "a.txt").unlink()
    (world.work / "a.txt").symlink_to(world.outside / "secret.txt")
    with pytest.raises(ToolError):
        run(tool, args)
    assert contents(world.outside / "secret.txt") == "SECRET"


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize(
    "path",
    [
        "../outside/new.txt",
        "out_link/new.txt",
        "out_file_link",
        "sub_link/new.txt",
        ".env",
        ".ssh/id_rsa",
        "missing_folder/new.txt",
        "sub",
        ".agentos-quarantine/new.txt",
    ],
)
def test_file_21_protected_outside_symlinked_and_impossible_paths_write_nothing(
    path: str, overwrite: bool, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(WriteFileTool(folders), {"path": path, "content": "X", "overwrite": overwrite})
    assert [p.name for p in world.outside.iterdir()] == ["secret.txt"]
    assert contents(world.outside / "secret.txt") == "SECRET"
    assert contents(world.work / ".env") == "KEY=1"
    assert [p.name for p in (world.work / "sub").iterdir()] == ["b.txt"]
    assert not (world.work / ".ssh" / "id_rsa").exists()


# FILE 25


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"content": "x"},
        {"path": "n.txt"},
        {"path": 1, "content": "x"},
        {"path": "n.txt", "content": 5},
        {"path": "n.txt", "content": "x", "overwrite": "yes"},
        {"path": "n.txt", "content": "lone \ud800 surrogate"},
    ],
)
def test_file_25_bad_arguments_or_text_that_cannot_be_written_give_a_tool_error(
    args: JsonObject, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(WriteFileTool(folders), args)
    assert not (world.work / "n.txt").exists()


# FILE 23


def test_file_23_the_write_approval_text_shows_the_real_path_the_size_and_a_preview(
    world: World, folders: AllowedFolders
) -> None:
    tool = WriteFileTool(folders)
    text = tool.describe({"path": "a.txt", "content": "x" * 300, "overwrite": True})
    assert str(world.work / "a.txt") in text
    assert "overwrite" in text
    assert "300 bytes" in text
    assert "x" * 200 in text
    assert "x" * 201 not in text
    assert "create" in tool.describe({"path": "a.txt", "content": "hi"})
    assert "tab\\tnewline\\n" in tool.describe({"path": "a.txt", "content": "tab\tnewline\n"})


def test_file_23_describing_a_call_that_will_be_refused_still_works(
    world: World, folders: AllowedFolders
) -> None:
    write = WriteFileTool(folders)
    delete = DeleteFileTool(folders, StandInTrash(world.bin))
    assert "../outside/secret.txt" in write.describe(
        {"path": "../outside/secret.txt", "content": "x"}
    )
    assert "../outside/secret.txt" in delete.describe({"path": "../outside/secret.txt"})
    write.describe({"path": 5, "content": 7})
    delete.describe({})


def test_file_23_the_delete_approval_text_shows_the_real_path_and_the_trash(
    world: World, folders: AllowedFolders
) -> None:
    text = DeleteFileTool(folders, StandInTrash(world.bin)).describe({"path": "a.txt"})
    assert str(world.work / "a.txt") in text
    assert "Trash" in text


# FILE 6 and 24


def test_file_6_a_delete_moves_the_file_to_the_trash_and_leaves_nothing_in_quarantine(
    world: World, folders: AllowedFolders
) -> None:
    trash = StandInTrash(world.bin)
    output = run(DeleteFileTool(folders, trash), {"path": "a.txt"})
    assert not (world.work / "a.txt").exists()
    (given,) = trash.calls
    assert given.startswith(f"{world.work}/.agentos-quarantine/")
    assert given.endswith("/a.txt")
    assert contents(world.bin / "1-a.txt") == "old"
    assert [p.name for p in (world.work / ".agentos-quarantine").iterdir()] == ["old"]
    assert "Trash" in output.for_model
    assert str(world.work / "a.txt") in output.for_audit


def test_file_24_deleting_a_file_with_the_same_name_again_works(
    world: World, folders: AllowedFolders
) -> None:
    tool = DeleteFileTool(folders, trash := StandInTrash(world.bin))
    run(tool, {"path": "a.txt"})
    (world.work / "a.txt").write_text("again")
    run(tool, {"path": "a.txt"})
    assert len(set(trash.calls)) == 2
    assert contents(world.bin / "2-a.txt") == "again"


# FILE 7


def test_file_7_a_symlink_swapped_in_after_assessment_never_trashes_the_file_it_points_to(
    world: World, folders: AllowedFolders
) -> None:
    trash = StandInTrash(world.bin)
    tool = DeleteFileTool(folders, trash)
    tool.assess({"path": "a.txt"})
    (world.work / "a.txt").unlink()
    (world.work / "a.txt").symlink_to(world.outside / "secret.txt")
    with pytest.raises(ToolError):
        run(tool, {"path": "a.txt"})
    assert contents(world.outside / "secret.txt") == "SECRET"
    assert trash.calls == []


def test_file_7_a_symlink_swapped_in_during_the_move_is_moved_as_a_link(
    world: World, folders: AllowedFolders
) -> None:
    with folders.resolve("a.txt") as target:
        (world.work / "a.txt").unlink()
        (world.work / "a.txt").symlink_to(world.outside / "secret.txt")
        held = quarantine(target)
    assert os.path.islink(held)
    assert not os.path.lexists(world.work / "a.txt")
    assert contents(world.outside / "secret.txt") == "SECRET"


# FILE 11


def test_file_11_when_the_trash_fails_the_file_stays_in_quarantine_and_the_error_says_where(
    world: World, folders: AllowedFolders
) -> None:
    trash = StandInTrash(world.bin, fails=True)
    with pytest.raises(ToolError) as caught:
        run(DeleteFileTool(folders, trash), {"path": "a.txt"})
    (held,) = trash.calls
    assert held in str(caught.value)
    assert contents(Path(held)) == "old"
    assert not (world.work / "a.txt").exists()
    assert list(world.bin.iterdir()) == []


# FILE 22


@pytest.mark.parametrize(
    "path",
    [
        "sub",
        ".",
        "missing.txt",
        "../outside/secret.txt",
        ".env",
        ".agentos-quarantine",
        ".agentos-quarantine/old/x/y",
        "out_file_link",
        "sub_link/b.txt",
    ],
)
def test_file_22_only_an_ordinary_allowed_file_is_deleted(
    path: str, world: World, folders: AllowedFolders
) -> None:
    trash = StandInTrash(world.bin)
    with pytest.raises(ToolError):
        run(DeleteFileTool(folders, trash), {"path": path})
    assert trash.calls == []
    assert contents(world.work / ".env") == "KEY=1"
    assert contents(world.work / "sub" / "b.txt") == "B"
    assert contents(world.work / ".agentos-quarantine" / "old" / "x" / "y") == "kept"
    assert contents(world.outside / "secret.txt") == "SECRET"


@pytest.mark.parametrize("args", [{}, {"path": 1}, {"path": None}])
def test_file_22_a_delete_needs_a_text_path(
    args: JsonObject, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(DeleteFileTool(folders, StandInTrash(world.bin)), args)


# Registration


def test_file_20_both_tools_register_and_describe_their_arguments(
    world: World, folders: AllowedFolders
) -> None:
    write = WriteFileTool(folders)
    delete = DeleteFileTool(folders, StandInTrash(world.bin))
    registry = ToolRegistry()
    registry.register(write)
    registry.register(delete)
    assert argument_types(write) == {
        "": "object",
        "path": "string",
        "content": "string",
        "overwrite": "boolean",
    }
    assert argument_types(delete) == {"": "object", "path": "string"}
    assert write.input_schema["required"] == ["path", "content"]
    assert delete.input_schema["required"] == ["path"]


# More of FILE 21, 23 and 24


@contextlib.contextmanager
def file_size_limit(limit: int) -> Generator[None]:
    """Makes any write past `limit` bytes fail, as a full disk would."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    old_handler = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, old_handler)


@pytest.mark.parametrize("overwrite", [False, True])
def test_file_21_a_write_that_fails_part_way_leaves_no_partial_or_temporary_file(
    overwrite: bool, world: World, folders: AllowedFolders
) -> None:
    name = "run.sh" if overwrite else "big.txt"
    before = sorted(p.name for p in world.work.iterdir())
    with file_size_limit(10), pytest.raises(ToolError):
        run(WriteFileTool(folders), {"path": name, "content": "x" * 100, "overwrite": overwrite})
    assert sorted(p.name for p in world.work.iterdir()) == before
    if overwrite:
        assert contents(world.work / "run.sh") == "#!/bin/sh"


def test_file_21_the_reasons_given_to_the_gate_name_the_file(
    world: World, folders: AllowedFolders
) -> None:
    write = WriteFileTool(folders)
    assert write.assess({"path": "a.txt", "content": "x", "overwrite": True}) == Risky(
        "overwrite a.txt"
    )
    assert DeleteFileTool(folders, StandInTrash(world.bin)).assess({"path": "a.txt"}) == Risky(
        "delete a.txt"
    )


def test_file_23_the_preview_shows_text_as_written_and_marks_where_it_was_cut(
    folders: AllowedFolders,
) -> None:
    tool = WriteFileTool(folders)
    assert "h\u00e9llo" in tool.describe({"path": "a.txt", "content": "h\u00e9llo"})
    assert tool.describe({"path": "a.txt", "content": "x" * 201}).endswith("...")
    assert not tool.describe({"path": "a.txt", "content": "x" * 200}).endswith("...")


def test_file_24_the_quarantine_folders_are_private_to_the_user(world: World) -> None:
    fresh = world.base / "fresh"
    fresh.mkdir()
    (fresh / "a.txt").write_text("old")
    allowed = AllowedFolders([fresh], home=world.base, agentos_home=fresh / ".agentos")
    trash = StandInTrash(world.bin, fails=True)
    with pytest.raises(ToolError):
        run(DeleteFileTool(allowed, trash), {"path": "a.txt"})
    allowed.close()
    (held,) = trash.calls
    for folder in (fresh / ".agentos-quarantine", Path(held).parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_file_24_a_move_that_fails_leaves_no_empty_quarantine_folder_behind(
    world: World, folders: AllowedFolders
) -> None:
    with folders.resolve("ghost.txt") as target, pytest.raises(ToolError):
        quarantine(target)
    assert [p.name for p in (world.work / ".agentos-quarantine").iterdir()] == ["old"]


# CODE 1-3: edit_file

EDIT_LIMIT = 10_000


def editor(folders: AllowedFolders) -> EditFileTool:
    return EditFileTool(folders, EDIT_LIMIT)


def test_code_1_a_unique_text_is_replaced_and_the_rest_and_the_mode_are_kept(
    world: World, folders: AllowedFolders
) -> None:
    path = world.work / "run.sh"
    path.write_text("#!/bin/sh\necho one\necho two\n")
    run(editor(folders), {"path": "run.sh", "old": "echo one", "new": "echo 1"})
    assert contents(path) == "#!/bin/sh\necho 1\necho two\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o755
    assert sorted(p.name for p in world.work.iterdir() if p.name.startswith(".agentos-tmp")) == []


def test_code_1_text_found_no_times_or_several_times_changes_nothing_and_says_how_many(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "a.txt").write_text("x\nx\ny\n")
    with pytest.raises(ToolError, match="0 matches"):
        run(editor(folders), {"path": "a.txt", "old": "z", "new": "w"})
    with pytest.raises(ToolError, match="2 matches"):
        run(editor(folders), {"path": "a.txt", "old": "x", "new": "w"})
    assert contents(world.work / "a.txt") == "x\nx\ny\n"


def test_code_1_replace_all_changes_every_match(world: World, folders: AllowedFolders) -> None:
    (world.work / "a.txt").write_text("x\nx\ny\n")
    run(editor(folders), {"path": "a.txt", "old": "x", "new": "w", "replace_all": True})
    assert contents(world.work / "a.txt") == "w\nw\ny\n"


@pytest.mark.parametrize(
    "path",
    [
        "../outside/secret.txt",
        "out_file_link",
        "sub_link/b.txt",
        ".env",
        ".ssh/id_rsa",
        ".agentos-quarantine/old/x/y",
        "missing.txt",
        "sub",
    ],
)
def test_code_1_protected_outside_symlinked_missing_and_folder_paths_change_nothing(
    path: str, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(editor(folders), {"path": path, "old": "E", "new": "X"})
    assert contents(world.outside / "secret.txt") == "SECRET"
    assert contents(world.work / ".env") == "KEY=1"
    assert [p.name for p in (world.work / "sub").iterdir()] == ["b.txt"]
    assert not (world.work / "missing.txt").exists()


def test_code_1_a_symlink_swapped_in_after_assessment_is_never_edited_through(
    world: World, folders: AllowedFolders
) -> None:
    tool = editor(folders)
    args: JsonObject = {"path": "a.txt", "old": "old", "new": "X"}
    tool.assess(args)
    (world.work / "a.txt").unlink()
    (world.work / "a.txt").symlink_to(world.outside / "secret.txt")
    with pytest.raises(ToolError):
        run(tool, {"path": "a.txt", "old": "SECRET", "new": "X"})
    assert contents(world.outside / "secret.txt") == "SECRET"


def test_code_1_a_write_that_fails_part_way_leaves_the_file_and_the_folder_as_they_were(
    world: World, folders: AllowedFolders
) -> None:
    before = sorted(p.name for p in world.work.iterdir())
    with file_size_limit(10), pytest.raises(ToolError):
        run(editor(folders), {"path": "a.txt", "old": "old", "new": "x" * 100})
    assert contents(world.work / "a.txt") == "old"
    assert sorted(p.name for p in world.work.iterdir()) == before


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"old": "old", "new": "x"},
        {"path": "a.txt", "new": "x"},
        {"path": "a.txt", "old": "old"},
        {"path": 1, "old": "old", "new": "x"},
        {"path": "a.txt", "old": 5, "new": "x"},
        {"path": "a.txt", "old": "old", "new": 5},
        {"path": "a.txt", "old": "", "new": "x"},
        {"path": "a.txt", "old": "old", "new": "x", "replace_all": "yes"},
        {"path": "a.txt", "old": "old", "new": "lone \ud800 surrogate"},
    ],
)
def test_code_1_bad_arguments_give_a_tool_error_and_change_nothing(
    args: JsonObject, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(editor(folders), args)
    assert contents(world.work / "a.txt") == "old"


def test_code_1_a_file_that_is_binary_or_over_the_read_limit_is_refused(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "bin.dat").write_bytes(b"ab\xff\xfe")
    (world.work / "big.txt").write_text("a" * (EDIT_LIMIT + 1))
    for name in ("bin.dat", "big.txt"):
        with pytest.raises(ToolError):
            run(editor(folders), {"path": name, "old": "a", "new": "b"})
    assert (world.work / "bin.dat").read_bytes() == b"ab\xff\xfe"
    assert contents(world.work / "big.txt") == "a" * (EDIT_LIMIT + 1)


@pytest.mark.parametrize("args", [{"path": "a.txt", "old": "old", "new": "x"}, {}, {"path": 5}])
def test_code_2_an_edit_always_needs_approval(args: JsonObject, folders: AllowedFolders) -> None:
    assert isinstance(decide(editor(folders), args), NeedsApproval)
    assert editor(folders).assess({"path": "a.txt"}) == Risky("edit a.txt")


def test_code_2_the_approval_shows_the_path_and_the_lines_removed_and_added_with_escapes(
    world: World, folders: AllowedFolders
) -> None:
    text = editor(folders).describe({"path": "a.txt", "old": "one\ntwo", "new": "three\x1b[31m"})
    assert str(world.work / "a.txt") in text
    assert "- one" in text
    assert "- two" in text
    assert "+ three\\u001b[31m" in text
    assert "\x1b" not in text
    assert text.split("\n")[1:] == ["- one", "- two", "+ three\\u001b[31m"]


def test_code_2_a_long_change_is_cut_by_lines_and_by_width_and_says_so(
    folders: AllowedFolders,
) -> None:
    old = "\n".join(f"line{n}" for n in range(100))
    text = editor(folders).describe({"path": "a.txt", "old": old, "new": "y" * 500})
    assert "- line0" in text
    assert "line99" not in text
    assert "80 more lines" in text
    assert "y" * 200 + "..." in text
    assert "y" * 201 not in text


def test_code_2_a_line_exactly_at_the_limits_is_shown_whole_without_a_cut_mark(
    folders: AllowedFolders,
) -> None:
    old = "\n".join(["two words"] * 19 + ["z" * 200])
    text = editor(folders).describe({"path": "a.txt", "old": old, "new": "x"})
    assert "- two words" in text
    assert "- " + "z" * 200 in text
    assert "..." not in text


def test_code_2_describing_a_call_that_will_be_refused_still_works(
    folders: AllowedFolders,
) -> None:
    tool = editor(folders)
    assert "../outside/secret.txt" in tool.describe(
        {"path": "../outside/secret.txt", "old": "a", "new": "b"}
    )
    tool.describe({})
    tool.describe({"path": 5, "old": 1, "new": None})


@pytest.mark.parametrize(
    ("before", "old", "new", "all_", "lines", "touched"),
    [
        ("a\nb\n", "b", "B", False, 2, "line 2"),
        ("a\nb", "b", "c", False, 2, "line 2"),
        ("a\nb\nc\nd\n", "b\nc", "B1\nB2\nB3", False, 5, "lines 2-4"),
        ("x\ny\nx\n", "x", "z", True, 3, "lines 1, 3"),
        ("a\nb", "b", "c\n", False, 2, "line 2"),
    ],
)
def test_code_3_the_result_gives_the_new_line_count_and_the_lines_touched(
    before: str,
    old: str,
    new: str,
    all_: bool,
    lines: int,
    touched: str,
    world: World,
    folders: AllowedFolders,
) -> None:
    (world.work / "a.txt").write_text(before)
    args: JsonObject = {"path": "a.txt", "old": old, "new": new, "replace_all": all_}
    output = run(editor(folders), args)
    assert f"now {lines} lines" in output.for_model
    assert touched in output.for_model


def test_code_3_the_audit_text_has_the_path_sizes_and_hashes_and_never_the_text(
    world: World, folders: AllowedFolders
) -> None:
    before, after = "keep\nclassified-old\n", "keep\nclassified-new!\n"
    (world.work / "a.txt").write_text(before)
    output = run(
        editor(folders), {"path": "a.txt", "old": "classified-old", "new": "classified-new!"}
    )
    audit = output.for_audit
    assert str(world.work / "a.txt") in audit
    assert f"{len(before)} -> {len(after)} bytes" in audit
    assert hashlib.sha256(before.encode()).hexdigest() in audit
    assert hashlib.sha256(after.encode()).hexdigest() in audit
    assert "classified" not in audit


def test_code_1_the_tool_registers_and_describes_its_arguments(folders: AllowedFolders) -> None:
    tool = editor(folders)
    ToolRegistry().register(tool)
    assert argument_types(tool) == {
        "": "object",
        "path": "string",
        "old": "string",
        "new": "string",
        "replace_all": "boolean",
    }
    assert tool.input_schema["required"] == ["path", "old", "new"]


def test_code_3_a_replacement_in_many_places_lists_the_first_ones_and_counts_the_rest(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "a.txt").write_text("x\n" * 30)
    args: JsonObject = {"path": "a.txt", "old": "x", "new": "y", "replace_all": True}
    output = run(editor(folders), args)
    assert "lines 1, 2, 3" in output.for_model
    assert "and 10 more" in output.for_model
    assert "30 replacements" in output.for_audit
    (world.work / "a.txt").write_text("x\n" * 20)
    assert "and" not in run(editor(folders), args).for_model.split("changed")[1]


@pytest.mark.parametrize(
    "path",
    [
        ".git/hooks/pre-commit",
        "sub/.GIT/hooks/pre-commit",
        ".git",
        ".vscode/tasks.json",
        ".bashrc",
        ".claude/commands/x.md",
    ],
)
def test_fix_1_the_file_tools_refuse_to_plant_files_that_run_later(
    path: str, world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git" / "hooks").mkdir(parents=True)
    (world.work / ".git" / "hooks" / "pre-commit").write_text("old")
    (world.work / ".bashrc").write_text("old")
    for call in (
        lambda: run(WriteFileTool(folders), {"path": path, "content": "x"}),
        lambda: run(WriteFileTool(folders), {"path": path, "content": "x", "overwrite": True}),
        lambda: run(editor(folders), {"path": path, "old": "old", "new": "new"}),
        lambda: run(DeleteFileTool(folders, StandInTrash(world.bin)), {"path": path}),
    ):
        with pytest.raises(ToolError):
            call()
    assert not (world.work / ".vscode").exists()
    assert (world.work / ".git" / "hooks" / "pre-commit").read_text() == "old"
    assert (world.work / ".bashrc").read_text() == "old"
    assert not (world.work / "sub" / ".GIT").exists()
