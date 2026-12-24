"""delete_file with the real Trash (docs/PLAN.md, LIVE 3). Run with -m live.

The file the test makes stays in the real Trash afterwards, for the user to empty.
"""

import asyncio
import uuid
from pathlib import Path

import pytest
from send2trash import send2trash

from agentos.tools.folders import AllowedFolders
from agentos.tools.writes import DeleteFileTool

pytestmark = pytest.mark.live


def test_live_3_a_deleted_file_ends_up_in_the_real_trash_and_nothing_else_changes(
    tmp_path: Path,
) -> None:
    work = (tmp_path / "work").resolve()
    work.mkdir()
    unique = uuid.uuid4().hex
    name = f"agentos-trash-check-{unique}.txt"
    (work / name).write_text(f"delete me {unique}")
    (work / "keep.txt").write_text("keep me")
    folders = AllowedFolders([work], home=Path.home(), agentos_home=tmp_path / "agentos")
    try:
        output = asyncio.run(DeleteFileTool(folders, send2trash).run({"path": name}))
    finally:
        folders.close()
    assert "deleted" in output.for_model.lower() or "trash" in output.for_model.lower()
    assert not (work / name).exists()
    assert (work / "keep.txt").read_text() == "keep me"
    quarantine = work / ".agentos-quarantine"
    assert not quarantine.exists() or not [p for p in quarantine.rglob("*") if p.is_file()]
    try:
        found = [p for p in (Path.home() / ".Trash").iterdir() if unique in p.name]
    except PermissionError:
        pytest.skip("macOS does not let this test list the Trash; the folder checks passed")
    assert len(found) == 1
    assert found[0].read_text() == f"delete me {unique}"
