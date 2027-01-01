"""Light tests for the rename tool (docs/PLAN.md, REN-1)."""

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from scripts.rename import main

OLD = "agent" + "os"
UP = OLD.upper()
MIXED = "Agent" + "OS"
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _scan_path() -> Path:
    """The scan test, wherever it is: pending before the rename, in tests/ after it."""
    root = SCRIPTS.parent
    return next(
        p
        for p in (root / "scripts/pending/test_no_old_name.py", root / "tests/test_no_old_name.py")
        if p.exists()
    )


def _scan_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("scan_under_test", _scan_path())
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FILES: dict[str, bytes] = {
    f"src/{OLD}/__init__.py": f"from {OLD}.core import x\nNAME = '{OLD}'\n".encode(),
    "pyproject.toml": (
        f'[project]\nname = "{OLD}"\n[project.scripts]\n{OLD} = "{OLD}.cli:main"\n'
    ).encode(),
    "docs/guide.md": f"Set {UP}_HOME. Files go in ~/{MIXED}/ and ~/.{OLD}.\n".encode(),
    "docs/DECISIONS.md": (
        f"# Decisions\n\n- 2026-12-19: Kept {OLD} for now.\n- 2027-01-05: New work on {OLD}.\n"
    ).encode(),
    "docs/handoff/old.md": f"{OLD} history\n".encode(),
    "LICENSE": f"{MIXED} licence text\n".encode(),
    "uv.lock": f'name = "{OLD}"\n'.encode(),
    "blob.bin": b"\x00\x01" + OLD.encode(),
    f"src/{OLD}/cli/oldnames.py": (
        f"import {OLD}.core\nOLD_HOME = '.{OLD}'\nOLD_VAR = '{UP}_HOME'\n".encode()
    ),
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    for rel, data in FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    pending = tmp_path / "scripts/pending"
    pending.mkdir(parents=True)
    (pending / "test_no_old_name.py").write_bytes(_scan_path().read_bytes())
    _git(tmp_path, "add", "-A")
    return tmp_path


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def test_ren_1_dry_run_lists_changes_and_writes_nothing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _snapshot(repo)
    assert main(["--dry-run", "--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert _snapshot(repo) == before
    assert f"move src/{OLD} -> src/sakha" in out
    assert "docs/guide.md:1:" in out
    assert "docs/DECISIONS.md:3:" not in out
    assert "docs/DECISIONS.md:4:" in out


def test_ren_1_real_run_renames_and_leaves_allowed_files_alone(repo: Path) -> None:
    before = _snapshot(repo)
    assert main(["--root", str(repo)]) == 0
    assert (
        repo / "src/sakha/__init__.py"
    ).read_text() == "from sakha.core import x\nNAME = 'sakha'\n"
    assert not (repo / f"src/{OLD}").exists()
    assert "sakha" in (repo / "pyproject.toml").read_text()
    guide = (repo / "docs/guide.md").read_text()
    assert guide == "Set SAKHA_HOME. Files go in ~/Sakha/ and ~/.sakha.\n"
    decisions = (repo / "docs/DECISIONS.md").read_text().splitlines()
    assert decisions[2] == f"- 2026-12-19: Kept {OLD} for now."
    assert decisions[3] == "- 2027-01-05: New work on sakha."
    for untouched in ("docs/handoff/old.md", "LICENSE", "uv.lock", "blob.bin"):
        assert (repo / untouched).read_bytes() == before[untouched]
    # Only the import in the migration module changes, never its old-name strings.
    assert (repo / "src/sakha/cli/oldnames.py").read_text() == (
        f"import sakha.core\nOLD_HOME = '.{OLD}'\nOLD_VAR = '{UP}_HOME'\n"
    )


def test_ren_1_second_run_changes_nothing(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--root", str(repo)])
    after_first = _snapshot(repo)
    capsys.readouterr()
    main(["--root", str(repo)])
    assert _snapshot(repo) == after_first
    assert "changed 0 files, 0 lines, 0 moves" in capsys.readouterr().out


def test_ren_1_scan_fails_before_and_passes_after(repo: Path) -> None:
    scan = _scan_module()
    assert scan.find_hits(repo)
    main(["--root", str(repo)])
    assert scan.find_hits(repo) == []
    assert (repo / "tests/test_no_old_name.py").exists()
    assert not (repo / "scripts/pending/test_no_old_name.py").exists()


def test_ren_1_refuses_when_the_new_folder_already_exists(repo: Path) -> None:
    (repo / "src/sakha").mkdir()
    (repo / "src/sakha/keep.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    before = _snapshot(repo)
    assert main(["--root", str(repo)]) == 1
    assert _snapshot(repo) == before
