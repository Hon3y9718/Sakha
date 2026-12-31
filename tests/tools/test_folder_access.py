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
