"""Acceptance tests for the request_folder_access tool (docs/PLAN.md, ACD 6 and 7)."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest

from agentos.core.gate import NeedsGrant
from agentos.core.grants import Grant
from agentos.core.models import ToolCall
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError
from agentos.tools.folderaccess import RequestFolderAccessTool
from agentos.tools.folders import AllowedFolders


@pytest.fixture
def home(tmp_path: Path) -> Path:
    base = tmp_path.resolve() / "home"
    for name in (".agentos", ".ssh", "Library/x", "Projects/foo", "Downloads", "work"):
        (base / name).mkdir(parents=True)
    (base / "Projects" / "file.txt").write_text("x")
    (base / "link").symlink_to(base / "Projects" / "foo")
    return base


@pytest.fixture
def folders(home: Path) -> Iterator[AllowedFolders]:
    grants = [Grant(str(home / "Downloads"), "read", Timestamp(1), "default")]
    allowed = AllowedFolders([home / "work"], home, home / ".agentos", grants)
    yield allowed
    allowed.close()


def request(path: str, mode: str = "read") -> ToolCall:
    return ToolCall("c1", "request_folder_access", {"path": path, "mode": mode})


def run(folders: AllowedFolders, path: str, mode: str = "read") -> str:
    tool = RequestFolderAccessTool(folders)
    return asyncio.run(tool.run({"path": path, "mode": mode})).for_model


def test_acd_6_a_request_names_the_resolved_folder_and_the_mode_asked_for(
    folders: AllowedFolders, home: Path
) -> None:
    resolved = str(home / "Projects" / "foo")
    for raw in (resolved, str(home / "Projects" / ".." / "Projects" / "foo"), str(home / "link")):
        assert folders.outside(request(raw)) == NeedsGrant(resolved, False)
        assert folders.outside(request(raw, "write")) == NeedsGrant(resolved, True)


def test_acd_6_a_write_request_inside_a_read_only_default_asks_to_widen_that_folder(
    folders: AllowedFolders, home: Path
) -> None:
    need = folders.outside(request(str(home / "Downloads"), "write"))
    assert need == NeedsGrant(str(home / "Downloads"), True)
    assert folders.outside(request(str(home / "Downloads"))) is None  # reading is already allowed


def test_acd_6_a_folder_that_can_never_be_granted_is_refused_with_the_reason_and_not_asked(
    folders: AllowedFolders, home: Path
) -> None:
    for place in (home, home / ".ssh", home / "Library" / "x", home / ".agentos"):
        assert folders.outside(request(str(place), "write")) is None
        with pytest.raises(ToolError, match="cannot be granted"):
            run(folders, str(place), "write")


def test_acd_6_what_is_not_a_folder_or_not_a_mode_is_refused_and_asked_about_nothing(
    folders: AllowedFolders, home: Path
) -> None:
    gone, a_file = str(home / "Projects" / "gone"), str(home / "Projects" / "file.txt")
    for path in (gone, a_file, "Projects/foo"):
        assert folders.outside(request(path)) is None
        with pytest.raises(ToolError):
            run(folders, path)
    assert folders.outside(request(str(home / "Projects"), "root")) is None
    with pytest.raises(ToolError, match="read or write"):
        run(folders, str(home / "Projects"), "root")


def test_acd_7_the_tool_only_reports_access_it_never_grants_any(
    folders: AllowedFolders, home: Path
) -> None:
    before = folders.paths
    with pytest.raises(ToolError, match="not given"):
        run(folders, str(home / "Projects" / "foo"))
    assert folders.paths == before
    assert "allowed" in run(folders, str(home / "Downloads"))
    with pytest.raises(ToolError, match="not given"):
        run(folders, str(home / "Downloads"), "write")  # read-only stays read-only
    assert tuple(folders.write_paths) == (str(home / "work"),)


def test_acd_6_the_tool_tells_the_model_what_to_send(folders: AllowedFolders) -> None:
    tool = RequestFolderAccessTool(folders)
    schema = tool.input_schema
    assert schema["type"] == "object"
    assert schema["required"] == ["path", "mode"]
    properties = schema["properties"]
    assert isinstance(properties, dict)
    assert set(properties) == {"path", "mode"}
    assert properties["path"]["type"] == "string"  # type: ignore[index]
    assert properties["mode"]["type"] == "string"  # type: ignore[index]
    assert properties["mode"]["enum"] == ["read", "write"]  # type: ignore[index]
    assert tool.describe({"path": "~/Projects", "mode": "write"}) == (
        "ask for write access to ~/Projects"
    )


def test_acd_6_the_tool_says_how_far_the_folder_is_allowed_to_the_model_and_the_audit_log(
    folders: AllowedFolders, home: Path
) -> None:
    tool = RequestFolderAccessTool(folders)
    for folder, mode, how in (
        (home / "Downloads", "read", "reading"),
        (home / "work", "write", "reading and writing"),
    ):
        output = asyncio.run(tool.run({"path": str(folder), "mode": mode}))
        assert output.for_model == f"{folder} is allowed for {how}"
        assert output.for_audit == output.for_model


def test_acd_6_a_write_is_allowed_only_inside_a_writable_folder(
    folders: AllowedFolders, home: Path
) -> None:
    assert folders.allows(str(home / "work" / "sub"), write=True)
    assert folders.allows(str(home / "Downloads"), write=False)
    assert not folders.allows(str(home / "Downloads"), write=True)
    assert not folders.allows(str(home / "Projects"), write=False)


def test_acd_6_a_path_is_taken_from_the_root_or_the_home(
    folders: AllowedFolders, home: Path
) -> None:
    assert folders.requested(str(home / "Projects")) == str(home / "Projects")
    assert folders.requested("~/Projects/foo") == str(home / "Projects" / "foo")
    with pytest.raises(ToolError, match="home folder itself"):
        folders.requested("~")


def test_acd_6_a_writable_folder_inside_a_read_only_one_stays_writable(home: Path) -> None:
    grants = [
        Grant(str(home / "Downloads"), "read", Timestamp(1), "default"),
        Grant(str(home / "Downloads" / "proj"), "write", Timestamp(1), "you"),
    ]
    (home / "Downloads" / "proj").mkdir()
    nested = AllowedFolders([], home, home / ".agentos", grants)
    try:
        with nested.resolve(str(home / "Downloads" / "proj" / "x.txt"), write=True) as target:
            assert target.path == str(home / "Downloads" / "proj" / "x.txt")
        with pytest.raises(ToolError, match="only granted for reading"):
            nested.resolve(str(home / "Downloads" / "x.txt"), write=True)
    finally:
        nested.close()


def test_acd_6_a_write_call_with_no_path_means_the_current_folder(home: Path) -> None:
    only_read = AllowedFolders(
        [], home, home / ".agentos", [Grant(str(home / "Downloads"), "read", Timestamp(1), "d")]
    )
    try:
        call = ToolCall("c1", "write_file", {"content": "x"})
        assert only_read.outside(call) == NeedsGrant(str(home / "Downloads"), True)
    finally:
        only_read.close()


def test_acd_6_the_tool_describes_each_argument_so_the_model_knows_what_to_send(
    folders: AllowedFolders,
) -> None:
    properties = RequestFolderAccessTool(folders).input_schema["properties"]
    assert isinstance(properties, dict)
    for name in ("path", "mode"):
        description = properties[name]["description"]  # type: ignore[index]
        assert isinstance(description, str)
        assert description.strip()
