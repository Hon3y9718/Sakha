"""Light tests for the Homebrew formula script (docs/PLAN.md, INS-4)."""

import hashlib
import tomllib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts.make_formula import main

BYTES = b"wheel bytes"


def wheel(tmp_path: Path, version: str = "0.0.1") -> Path:
    path = tmp_path / f"sakha-{version}-py3-none-any.whl"
    path.write_bytes(BYTES)
    return path


def test_ins_4_the_formula_holds_the_version_url_and_checksum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(wheel(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert hashlib.sha256(BYTES).hexdigest() in out
    assert (
        "https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/sakha-0.0.1-py3-none-any.whl"
        in out
    )
    assert 'version "0.0.1"' in out
    assert 'depends_on "uv"' in out
    assert 'depends_on "node"' in out
    assert "class Sakha < Formula" in out


def test_ins_4_a_given_url_prefix_is_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(wheel(tmp_path)), "https://example.org/rel/"]) == 0
    assert 'url "https://example.org/rel/sakha-0.0.1-py3-none-any.whl"' in capsys.readouterr().out


def test_ins_4_the_same_wheel_gives_the_same_output_and_no_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = str(wheel(tmp_path, "0.0.1rc1"))
    main([path])
    first = capsys.readouterr().out
    main([path])
    assert capsys.readouterr().out == first
    assert "sk-" not in first
    assert "token" not in first.lower()


@settings(max_examples=60)
@given(
    st.text(
        alphabet=st.sampled_from(list("\"'`$;&|<>(){}[]\\#*?! \n~\x00")),
        min_size=1,
    ),
    st.sampled_from(["", "1.0", "1.0rc1"]),
)
def test_ins_4_a_version_with_a_metacharacter_is_refused(bad: str, good: str) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"sakha-{good}{bad}-py3-none-any.whl"
        try:
            path.write_bytes(BYTES)
        except OSError, ValueError:
            return
        assert main([str(path)]) == 2


def test_ins_4_a_prefix_that_could_break_out_of_the_string_is_refused(tmp_path: Path) -> None:
    assert main([str(wheel(tmp_path)), 'https://x.org/"#{system}/']) == 2


def test_ins_4_the_formula_installs_a_file_with_the_real_wheel_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(wheel(tmp_path))]) == 0
    install = [line for line in capsys.readouterr().out.splitlines() if '"pip", "install"' in line]
    assert len(install) == 1
    assert "cached_download" not in install[0]
    assert "sakha-0.0.1-py3-none-any.whl" in install[0]


def test_rel_1_the_formula_builds_its_environment_with_the_python_it_depends_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(wheel(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert 'depends_on "python@3.14"' in out
    venv = [line for line in out.splitlines() if '"venv"' in line]
    assert len(venv) == 1
    assert 'Formula["python@3.14"].opt_bin/"python3.14"' in venv[0]


def test_rel_2_the_description_is_the_same_in_the_formula_and_the_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wanted = "Agent-first runtime that does tasks on your behalf"
    assert main([str(wheel(tmp_path))]) == 0
    assert f'desc "{wanted}"' in capsys.readouterr().out
    pyproject = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    assert pyproject["project"]["description"] == wanted


def test_rel_3_the_install_page_says_to_trust_the_tap_before_installing_from_it() -> None:
    page = (Path(__file__).resolve().parents[2] / "docs/install.md").read_text()
    assert page.index("brew trust Sakha-AI/sakha") < page.index("brew install Sakha-AI/sakha/sakha")
    assert "python@3.14" in page
