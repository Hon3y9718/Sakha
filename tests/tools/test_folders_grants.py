"""Acceptance tests for folder modes and the outside-every-grant decision (PLAN ACC 3-5)."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.gate import NeedsGrant
from agentos.core.grants import Grant, refusal
from agentos.core.models import ToolCall
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool


@dataclass(frozen=True)
class World:
    base: Path
    work: Path  # allowed in the config: read and write
    desktop: Path  # granted for reading, holds an .env
    outside: Path
    home: Path
    agentos: Path


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(
        base, base / "work", base / "home" / "Desktop", base / "outside", base / "home",
        base / "home" / ".agentos",
    )  # fmt: skip
    for folder in (
        w.work,
        w.desktop / "sub",
        w.outside,
        w.home / ".ssh",
        w.agentos,
        w.work / "sub",
    ):
        folder.mkdir(parents=True, exist_ok=True)
    (w.desktop / "note.txt").write_text("hello read root")
    (w.desktop / ".env").write_text("KEY=secret")
    (w.outside / "other.txt").write_text("outside")
    (w.work / "link").symlink_to(w.outside)
    return w


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    grant = Grant(str(world.desktop), "read", Timestamp(1), "cli")
    allowed = AllowedFolders([world.work], world.home, world.agentos, [grant])
    yield allowed
    allowed.close()


def call(name: str, **args: object) -> ToolCall:
    return ToolCall("c1", name, args)  # type: ignore[arg-type]


def run(tool: ListDirTool | ReadFileTool | GlobTool | SearchTool, **args: object) -> str:
    return asyncio.run(tool.run(args)).for_model  # type: ignore[arg-type]


def test_acc_4_a_read_grant_allows_reading_listing_globbing_and_searching(
    world: World, folders: AllowedFolders
) -> None:
    here = str(world.desktop)
    assert "hello read root" in run(ReadFileTool(folders, 10000), path=f"{here}/note.txt")
    assert "note.txt" in run(ListDirTool(folders), path=here)
    assert "note.txt" in run(GlobTool(folders), pattern="*.txt", path=here)
    assert "note.txt" in run(SearchTool(folders, 10000), text="hello", path=here)


def test_acc_4_a_read_grant_refuses_writes_edits_and_deletes(
    world: World, folders: AllowedFolders
) -> None:
    here = str(world.desktop)
    attempts = (
        (WriteFileTool(folders), {"path": f"{here}/new.txt", "content": "x"}),
        (WriteFileTool(folders), {"path": f"{here}/note.txt", "content": "x", "overwrite": True}),
        (EditFileTool(folders, 10000), {"path": f"{here}/note.txt", "old": "hello", "new": "bye"}),
        (DeleteFileTool(folders, lambda _: None), {"path": f"{here}/note.txt"}),
    )
    for tool, args in attempts:
        with pytest.raises(ToolError, match="only granted for reading"):
            asyncio.run(tool.run(args))  # type: ignore[arg-type]
    assert sorted(p.name for p in world.desktop.iterdir()) == [".env", "note.txt", "sub"]
    assert (world.desktop / "note.txt").read_text() == "hello read root"


def test_acc_4_a_write_folder_inside_a_read_folder_can_still_be_written(
    world: World, folders: AllowedFolders
) -> None:
    folders.add(world.desktop / "sub", "write")
    with folders.resolve(f"{world.desktop}/sub/new.txt", write=True) as target:
        assert target.path == f"{world.desktop}/sub/new.txt"
    with pytest.raises(ToolError):
        folders.resolve(f"{world.desktop}/new.txt", write=True)


def test_acc_5_the_protected_names_are_refused_inside_every_grant(
    world: World, folders: AllowedFolders
) -> None:
    folders.add(world.desktop, "write")
    for path in (f"{world.desktop}/.env", f"{world.work}/.env"):
        with pytest.raises(ToolError, match="protected"):
            folders.resolve(path)
    assert ".env" not in run(ListDirTool(folders), path=str(world.desktop))
    with pytest.raises(ToolError):
        asyncio.run(ReadFileTool(folders, 100).run({"path": f"{world.desktop}/.env"}))


def test_acc_3_adding_and_removing_a_folder_takes_effect_on_the_next_call(
    world: World, folders: AllowedFolders
) -> None:
    other = world.base / "other"
    other.mkdir()
    with pytest.raises(ToolError):
        folders.resolve(str(other))
    folders.add(other, "read")
    folders.resolve(str(other)).close()
    assert str(other) in folders.paths
    assert folders.remove(other) is True
    with pytest.raises(ToolError):
        folders.resolve(str(other))
    assert folders.remove(other) is False


def test_acc_4_adding_a_folder_again_replaces_its_mode(
    world: World, folders: AllowedFolders
) -> None:
    folders.add(world.desktop, "write")
    folders.resolve(f"{world.desktop}/new.txt", write=True).close()
    folders.add(world.desktop, "read")
    with pytest.raises(ToolError):
        folders.resolve(f"{world.desktop}/new.txt", write=True)
    assert folders.paths.count(str(world.desktop)) == 1


@pytest.mark.parametrize("spelling", ["", "/.", "/../home", "/Desktop/..", "/./Desktop/../.SSH"])
def test_acc_4_a_refused_place_cannot_be_added_however_it_is_spelled(
    world: World, folders: AllowedFolders, spelling: str
) -> None:
    before = folders.paths
    with pytest.raises(ToolError, match="cannot be granted"):
        folders.add(Path(str(world.home) + spelling), "write")
    assert folders.paths == before


def test_acc_4_a_link_to_a_refused_place_cannot_be_added(
    world: World, folders: AllowedFolders
) -> None:
    (world.base / "innocent").symlink_to(world.home / ".ssh")
    with pytest.raises(ToolError, match="cannot be granted"):
        folders.add(world.base / "innocent", "read")


def test_acc_4_a_grant_list_with_a_refused_place_does_not_start(world: World) -> None:
    bad = Grant(str(world.home), "write", Timestamp(1), "cli")
    with pytest.raises(ToolError):
        AllowedFolders([world.work], world.home, world.agentos, [bad])


def test_acc_3_a_path_outside_every_folder_needs_a_grant_with_its_resolved_path(
    world: World, folders: AllowedFolders
) -> None:
    out = str(world.outside)
    link = world.work / "link"
    for raw in (
        out,
        f"{out}/",
        f"{out}/.",
        f"{link}",
        f"{world.work}/sub/../link",
        "link",
        "~/../outside",
    ):
        need = folders.outside(call("list_dir", path=raw))
        assert need == NeedsGrant(out, False), raw
    assert folders.outside(call("read_file", path=f"{out}/other.txt")) == NeedsGrant(out, False)
    assert folders.outside(call("write_file", path=f"{out}/other.txt")) == NeedsGrant(out, True)
    assert folders.outside(call("shell", command="ls", cwd=out)) == NeedsGrant(out, False)


def test_acc_3_a_home_relative_path_is_resolved_before_the_decision(
    world: World, folders: AllowedFolders
) -> None:
    (world.home / "Downloads").mkdir()
    need = folders.outside(call("glob", pattern="*", path="~/Downloads"))
    assert need == NeedsGrant(str(world.home / "Downloads"), False)


def test_acc_3_a_path_inside_a_folder_needs_no_grant(world: World, folders: AllowedFolders) -> None:
    for args in (
        {"path": f"{world.work}/sub"},
        {"path": "sub"},
        {"path": f"{world.desktop}/note.txt"},
    ):
        assert folders.outside(call("read_file", **args)) is None
    assert folders.outside(call("shell", command="ls")) is None


def test_acc_3_writing_into_a_read_folder_needs_it_granted_for_writing(
    world: World, folders: AllowedFolders
) -> None:
    need = folders.outside(call("edit_file", path=f"{world.desktop}/note.txt"))
    assert need == NeedsGrant(str(world.desktop), True)
    assert folders.outside(call("write_file", path=f"{world.work}/x.txt")) is None


def test_acc_3_a_place_that_may_never_be_granted_is_not_offered_a_grant(
    world: World, folders: AllowedFolders
) -> None:
    for raw in (
        str(world.home),
        f"{world.home}/.ssh",
        f"{world.home}/.ssh/id",
        str(world.agentos),
        "/",
        "/etc",
    ):
        assert folders.outside(call("list_dir", path=raw)) is None, raw


def test_acc_3_calls_that_name_no_path_or_other_tools_need_no_grant(
    world: World, folders: AllowedFolders
) -> None:
    assert folders.outside(call("read_file", path=5)) is None
    assert folders.outside(call("read_file", path="a\x00b")) is None
    assert folders.outside(call("lookup", path=str(world.outside))) is None
    assert folders.outside(call("list_dir", path=str(world.work / "missing" / "x"))) is None
    assert folders.outside(call("glob", pattern="*")) is None  # no path means the first folder


def test_acc_3_with_no_folder_a_relative_path_names_nothing_to_grant(world: World) -> None:
    empty = AllowedFolders([], world.home, world.agentos)
    assert empty.outside(call("list_dir", path="sub")) is None
    empty.close()


_PIECES = st.sampled_from(
    ["..", ".", "sub", "link", "deep", "note.txt", "other.txt", "Desktop", ".ssh", "~", "", "SUB"]
)


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> World:
    base = tmp_path_factory.mktemp("tree").resolve()
    w = World(base, base / "work", base / "home" / "Desktop", base / "outside", base / "home",
              base / "home" / ".agentos")  # fmt: skip
    for folder in (
        w.work / "sub" / "deep",
        w.desktop,
        w.outside / "sub",
        w.home / ".ssh",
        w.agentos,
    ):
        folder.mkdir(parents=True)
    for file in (w.work / "note.txt", w.outside / "other.txt", w.desktop / "note.txt"):
        file.write_text("x")
    (w.work / "link").symlink_to(w.outside)
    (w.work / "sub" / "back").symlink_to(w.home)
    (w.outside / "home").symlink_to(w.home)
    return w


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=300)
@given(
    start=st.sampled_from(["", "/", "~/", "link/", "sub/back/"]),
    pieces=st.lists(_PIECES, min_size=1, max_size=6),
    root=st.sampled_from(["work", "outside", "desktop", "home", "none"]),
)
def test_acc_3_no_spelling_of_a_path_lets_a_tool_reach_a_file_outside_the_folders(
    tree: World, start: str, pieces: list[str], root: str
) -> None:
    named = {"work": tree.work, "outside": tree.outside, "desktop": tree.desktop, "home": tree.home}
    prefix = f"{named[root]}/" if root in named and start == "/" else start
    raw = prefix + "/".join(pieces)
    grant = Grant(str(tree.desktop), "read", Timestamp(1), "cli")
    folders = AllowedFolders([tree.work], tree.home, tree.agentos, [grant])
    try:
        for name, write in (("read_file", False), ("write_file", True)):
            try:
                with folders.resolve(raw, write=write) as target:
                    roots = [str(tree.work)] if write else [str(tree.work), str(tree.desktop)]
                    assert any(target.path.startswith(r + "/") or target.path == r for r in roots)
            except ToolError:
                pass
            need = folders.outside(call(name, path=raw))
            if need is not None:
                assert Path(need.path).is_dir()
                assert need.write == write
                never = refusal(
                    _parts(need.path),
                    home=_parts(str(tree.home)),
                    agentos_home=_parts(str(tree.agentos)),
                )
                assert never is None
    finally:
        folders.close()


def test_acc_6_no_file_tool_can_write_or_edit_inside_the_agentos_home_even_in_a_write_grant(
    world: World,
) -> None:
    config = world.agentos / "config.toml"
    config.write_text('model = "ollama:llama"\n')
    allowed = AllowedFolders([world.home / "Desktop", world.home], world.home, world.agentos)
    try:
        for tool, args in (
            (WriteFileTool(allowed), {"path": str(config), "content": "x", "overwrite": True}),
            (WriteFileTool(allowed), {"path": str(world.agentos / "new"), "content": "x"}),
            (EditFileTool(allowed, 1000), {"path": str(config), "old": "model", "new": "x"}),
            (DeleteFileTool(allowed, lambda _: None), {"path": str(config)}),
        ):
            with pytest.raises(ToolError, match="protected"):
                asyncio.run(tool.run(args))  # type: ignore[arg-type]
        with pytest.raises(ToolError):
            allowed.add(world.agentos, "write")
    finally:
        allowed.close()
    assert config.read_text() == 'model = "ollama:llama"\n'


def test_acc_4_a_write_outside_every_folder_says_so_and_a_relative_or_refused_add_names_the_path(
    world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError, match="outside the allowed folders"):
        folders.resolve(str(world.outside / "x"), write=True)
    with pytest.raises(ToolError, match="absolute") as relative:
        folders.add(Path("Desktop"), "read")
    assert "Desktop" in str(relative.value)
    with pytest.raises(ToolError, match="cannot be granted") as refused:
        folders.add(world.home, "read")
    assert str(world.home) in str(refused.value)


def test_acc_4_a_bare_tilde_means_the_home_folder(world: World) -> None:
    allowed = AllowedFolders([world.home], world.home, world.agentos)
    try:
        with allowed.resolve("~") as target:
            assert target.path == str(world.home)
    finally:
        allowed.close()


def test_acc_4_writing_to_a_read_folder_is_refused_whatever_way_the_path_is_written(
    world: World,
) -> None:
    grant = Grant(str(world.desktop), "read", Timestamp(1), "cli")
    allowed = AllowedFolders([], world.home, world.agentos, [grant])
    try:
        for raw in ("~/Desktop/new.txt", "new.txt", f"{world.desktop}/new.txt"):
            with pytest.raises(ToolError, match="only granted for reading"):
                allowed.resolve(raw, write=True)
            allowed.resolve(raw).close()  # reading the same place is fine
    finally:
        allowed.close()
