"""Light tests for the install link check (docs/PLAN.md, INS-10)."""

from pathlib import Path

import pytest

from scripts.check_install_link import main


def test_ins_10_two_identical_scripts_pass(tmp_path: Path) -> None:
    a, b = tmp_path / "a.sh", tmp_path / "b.sh"
    a.write_text("echo hi\n")
    b.write_text("echo hi\n")
    assert main([str(a), str(b)]) == 0


def test_ins_10_scripts_that_differ_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = tmp_path / "a.sh", tmp_path / "b.sh"
    a.write_text("echo hi\n")
    b.write_text("echo hi!\n")
    assert main([str(a), str(b)]) == 1
    assert "differ" in capsys.readouterr().err


def test_ins_10_a_plain_http_link_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a = tmp_path / "a.sh"
    a.write_text("x")
    assert main(["http://example.org/install.sh", str(a)]) == 1
    assert "https" in capsys.readouterr().err


def test_ins_10_a_missing_file_fails(tmp_path: Path) -> None:
    a = tmp_path / "a.sh"
    a.write_text("x")
    assert main([str(a), str(tmp_path / "gone.sh")]) == 1
