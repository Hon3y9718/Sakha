"""Tests for the downloadable installer (docs/PLAN.md, INS-3, INS-7, INS-9)."""

import hashlib
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "install.sh"
VERSION = "0.0.1"
WHEEL = f"agentos-{VERSION}-py3-none-any.whl"

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def make_wheel(path: Path) -> None:
    dist = f"agentos-{VERSION}.dist-info"
    files = {
        "agentos/__init__.py": "",
        "agentos/__main__.py": f"def main():\n    print('agentos {VERSION}')\n",
        f"{dist}/METADATA": f"Metadata-Version: 2.1\nName: agentos\nVersion: {VERSION}\n",
        f"{dist}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{dist}/entry_points.txt": "[console_scripts]\nagentos = agentos.__main__:main\n",
        f"{dist}/RECORD": "",
    }
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)


def release(tmp_path: Path, corrupt: bool = False) -> Path:
    folder = tmp_path / "release"
    folder.mkdir()
    wheel = folder / WHEEL
    make_wheel(wheel)
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    (folder / "SHA256SUMS").write_text(f"{digest}  {WHEEL}\n")
    if corrupt:
        data = bytearray(wheel.read_bytes())
        data[40] ^= 0xFF
        wheel.write_bytes(bytes(data))
    return folder


def run(tmp_path: Path, folder: Path) -> tuple[subprocess.CompletedProcess[str], Path]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "UV_OFFLINE": "1",
        "UV_PYTHON_DOWNLOADS": "never",
    }
    done = subprocess.run(
        ["sh", str(SCRIPT), "--base", str(folder), "--version", VERSION],
        env=env,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
    )
    return done, home


@needs_uv
def test_ins_3_a_good_release_installs_and_prints_the_version(tmp_path: Path) -> None:
    done, home = run(tmp_path, release(tmp_path))
    assert done.returncode == 0, done.stderr
    assert VERSION in done.stdout
    assert (home / ".local" / "bin" / "agentos").exists()


@needs_uv
def test_ins_3_a_changed_wheel_installs_nothing_and_names_the_mismatch(tmp_path: Path) -> None:
    done, home = run(tmp_path, release(tmp_path, corrupt=True))
    assert done.returncode != 0
    assert "does not match" in (done.stdout + done.stderr)
    assert not (home / ".local" / "bin" / "agentos").exists()


@needs_uv
def test_ins_3_a_wheel_missing_from_the_checksums_is_refused(tmp_path: Path) -> None:
    folder = release(tmp_path)
    (folder / "SHA256SUMS").write_text("")
    done, home = run(tmp_path, folder)
    assert done.returncode != 0
    assert not (home / ".local" / "bin" / "agentos").exists()


@needs_uv
def test_ins_9_nothing_is_written_outside_dot_local(tmp_path: Path) -> None:
    done, home = run(tmp_path, release(tmp_path))
    assert done.returncode == 0, done.stderr
    outside = [
        p for p in home.rglob("*") if p.is_file() and p.relative_to(home).parts[0] != ".local"
    ]
    assert outside == []
    assert not (home / ".agentos").exists()


def test_ins_9_the_script_has_no_sudo_and_never_reads_dotenv() -> None:
    text = SCRIPT.read_text()
    assert not re.search(r"\bsudo\b", text)
    assert ".env" not in text


def test_ins_3_a_cut_off_download_runs_nothing() -> None:
    lines = [ln for ln in SCRIPT.read_text().splitlines() if ln and not ln.startswith("#")]
    top = [ln for ln in lines if not ln.startswith((" ", "\t"))]
    assert top == ["main() {", "}", 'main "$@"']


def workflow() -> str:
    return (ROOT / ".github/workflows/ci.yml").read_text()


def test_ins_7_every_action_is_pinned_to_a_full_hash() -> None:
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", workflow(), re.M)
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref


def test_ins_7_release_waits_for_the_build_and_the_owner() -> None:
    release_job = workflow().split("\n  release:\n", 1)[1]
    assert "needs: [build]" in release_job
    assert "environment: release" in release_job
    assert "install.sh" in release_job


def test_ins_7_release_attests_the_assets_with_minimal_permissions() -> None:
    release_job = workflow().split("\n  release:\n", 1)[1]
    assert "actions/attest-build-provenance@" in release_job
    assert "id-token: write" in release_job
    assert "attestations: write" in release_job
    assert "id-token" not in workflow().split("\n  release:\n", 1)[0]


def test_ins_7_the_build_checks_the_tag_and_checksums_the_installer() -> None:
    build = workflow().split("\n  build:\n", 1)[1].split("\n  release:\n", 1)[0]
    assert "check_dist.py" in build
    assert "--tag" in build
    assert re.search(r"sha256sum[^\n]*install\.sh", build)
