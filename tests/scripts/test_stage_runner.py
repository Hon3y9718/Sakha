"""Tests for staging the shell runner into the package and the built wheel (INS-1, INS-2)."""

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from scripts.stage_runner import stage

ROOT = Path(__file__).resolve().parents[2]
UV_BUILD_ENV = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONPATH"}}


def copy_project(dest: Path) -> Path:
    """A minimal copy of the repository (no .env, tests or docs) to build in."""
    files = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "ls-files",
            "-z",
            "--",
            "pyproject.toml",
            "LICENSE",
            "Readme.md",
            "src",
            "srt-runner",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    for name in filter(None, files):
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    return dest


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """A wheel built from a copy of the repository with a tiny stand-in node_modules."""
    project = copy_project(tmp_path_factory.mktemp("project"))
    (project / ".env").write_text("SECRET=1\n")
    (project / "docs" / "handoff").mkdir(parents=True)
    (project / "docs" / "handoff" / "note.md").write_text("x")
    (project / "tests").mkdir()
    (project / "tests" / "test_x.py").write_text("x")
    stage(project, install=False)
    module = project / "src" / "agentos" / "srt-runner" / "node_modules" / "dep"
    module.mkdir(parents=True)
    (module / "index.js").write_text("export {}\n")
    out = tmp_path_factory.mktemp("dist")
    subprocess.run(
        ["uv", "build", "--out-dir", str(out)],
        cwd=project,
        env=UV_BUILD_ENV,
        check=True,
        capture_output=True,
    )
    return project, next(out.glob("*.whl"))


def test_ins_1_the_staged_runner_has_sources_and_lock_files_but_no_tests(tmp_path: Path):
    project = copy_project(tmp_path)
    runner = stage(project, install=False)
    names = {p.name for p in runner.iterdir()}
    assert {
        "runner.mjs",
        "denials.mjs",
        "protocol.mjs",
        "package.json",
        "package-lock.json",
    } <= names
    assert "tests" not in names


def test_ins_1_the_wheel_holds_the_runner_and_nothing_from_secrets_tests_or_handoff(
    built: tuple[Path, Path],
):
    _, wheel = built
    names = zipfile.ZipFile(wheel).namelist()
    for needed in ("runner.mjs", "package-lock.json", "node_modules/dep/index.js"):
        assert f"agentos/srt-runner/{needed}" in names
    forbidden = (".env", "tests/", ".claude/", "docs/")
    assert not [n for n in names if any(part in n for part in forbidden)]


def test_ins_2_an_installed_wheel_prints_the_version_and_finds_the_runner(
    built: tuple[Path, Path], tmp_path: Path
):
    project, wheel = built
    venv = tmp_path / "venv"
    bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
    env = {k: v for k, v in UV_BUILD_ENV.items() if k != "UV_PROJECT_ENVIRONMENT"}
    subprocess.run(
        ["uv", "venv", str(venv)], cwd=tmp_path, env=env, check=True, capture_output=True
    )
    install = subprocess.run(
        ["uv", "pip", "install", "--offline", "--python", str(bin_dir / "python"), str(wheel)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    if install.returncode != 0:
        pytest.skip(f"the dependencies are not in the offline cache: {install.stderr[-200:]}")
    version = subprocess.run(
        [str(bin_dir / "agentos"), "--version"],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    expected = next(
        line
        for line in (project / "pyproject.toml").read_text().splitlines()
        if line.startswith("version")
    ).split('"')[1]
    assert expected in version
    found = subprocess.run(
        [
            str(bin_dir / "python"),
            "-I",
            "-c",
            "from agentos.tools.shell import RUNNER_SCRIPT; print(RUNNER_SCRIPT)",
        ],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert Path(found).is_file()
    assert venv in Path(found).parents
