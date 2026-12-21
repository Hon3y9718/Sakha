"""Acceptance tests for write_file and delete_file (docs/PLAN.md, GATE 7-8, FILE 5-7, 11, 20-25)."""

import asyncio
import contextlib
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
from agentos.tools.writes import DeleteFileTool, WriteFileTool, quarantine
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


def run(tool: WriteFileTool | DeleteFileTool, args: JsonObject) -> ToolOutput:
    return asyncio.run(tool.run(args))


def contents(path: Path) -> str:
    return path.read_text()


# GATE 7 and 8


def decide(tool: WriteFileTool | DeleteFileTool, args: JsonObject) -> GateDecision:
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
