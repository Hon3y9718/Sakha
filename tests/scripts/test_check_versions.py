"""Light tests for the release version check (docs/PLAN.md, INS-7)."""

import json
from pathlib import Path

import pytest

from scripts.check_versions import main


def make_root(tmp_path: Path, py: str = "1.2.3", npm: str = "1.2.3", sh: str = "1.2.3") -> Path:
    (tmp_path / "npm").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{py}"\n')
    (tmp_path / "npm/package.json").write_text(json.dumps({"version": npm}))
    (tmp_path / "install.sh").write_text(f'main() {{\n    default_version="{sh}"\n}}\n')
    return tmp_path


def test_ins_7_matching_versions_and_tag_pass(tmp_path: Path) -> None:
    assert main(["--tag", "v1.2.3"], root=make_root(tmp_path)) == 0


def test_ins_7_matching_versions_pass_without_a_tag(tmp_path: Path) -> None:
    assert main([], root=make_root(tmp_path)) == 0


@pytest.mark.parametrize("field", ["npm", "sh", "py"])
def test_ins_7_a_channel_with_another_version_fails(
    tmp_path: Path, field: str, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_root(tmp_path, **{field: "9.9.9"})
    assert main(["--tag", "v1.2.3"], root=root) == 1
    assert "differ" in capsys.readouterr().err


def test_ins_7_a_tag_with_another_version_fails(tmp_path: Path) -> None:
    assert main(["--tag", "v1.2.4"], root=make_root(tmp_path)) == 1


def test_ins_7_the_real_repository_agrees() -> None:
    assert main([]) == 0
