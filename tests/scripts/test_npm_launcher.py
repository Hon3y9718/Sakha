"""Light tests for the npm launcher package (docs/PLAN.md, INS-5)."""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NPM = ROOT / "npm"


def package() -> dict[str, object]:
    return json.loads((NPM / "package.json").read_text())


def test_ins_5_the_package_has_no_dependencies_and_no_install_scripts() -> None:
    pkg = package()
    for key in ("dependencies", "optionalDependencies", "peerDependencies", "bundleDependencies"):
        assert not pkg.get(key)
    scripts = pkg.get("scripts", {})
    assert isinstance(scripts, dict)
    for hook in ("preinstall", "install", "postinstall", "prepare"):
        assert hook not in scripts


def test_ins_5_the_package_is_apache_licensed_and_matches_the_project_version() -> None:
    pkg = package()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert pkg["license"] == "Apache-2.0"
    assert pkg["version"] == project["version"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_ins_5_the_launcher_tests_pass() -> None:
    tests = sorted(str(p) for p in (NPM / "test").glob("*.test.mjs"))
    result = subprocess.run(
        ["node", "--test", *tests], capture_output=True, text=True, cwd=ROOT, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
