"""Acceptance tests for the AgentOS folder (docs/PLAN.md, STA 2)."""

import stat
from pathlib import Path

import pytest

from agentos.cli.home import HomeError, prepare_home, read_config, resolve_home, write_config


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# STA 2: where it is


def test_sta_2_the_folder_is_agentos_home_if_set_otherwise_dot_agentos_in_the_users_home(
    tmp_path: Path,
) -> None:
    assert resolve_home({}, tmp_path) == tmp_path / ".agentos"
    assert (
        resolve_home({"AGENTOS_HOME": str(tmp_path / "elsewhere")}, tmp_path)
        == tmp_path / "elsewhere"
    )
    assert resolve_home({"AGENTOS_HOME": ""}, tmp_path) == tmp_path / ".agentos"
    assert resolve_home({"AGENTOS_HOME": "~/mine"}, tmp_path) == Path("~/mine").expanduser()


# STA 2: creating it


def test_sta_2_a_missing_folder_is_created_private_to_the_user(tmp_path: Path) -> None:
    home = tmp_path / "deep" / ".agentos"
    assert prepare_home(home) == []
    assert home.is_dir()
    assert mode(home) == 0o700


def test_sta_2_a_private_folder_with_private_files_gives_no_warning(tmp_path: Path) -> None:
    home = tmp_path / ".agentos"
    home.mkdir(mode=0o700)
    for name in ("config.toml", "agentos.db"):
        (home / name).write_text("x")
        (home / name).chmod(0o600)
    assert prepare_home(home) == []


@pytest.mark.parametrize(
    ("name", "loose", "fix"),
    [(".", 0o755, "700"), ("config.toml", 0o644, "600"), ("agentos.db", 0o664, "600")],
)
def test_sta_2_something_other_users_can_read_gets_a_warning_naming_it_and_the_fix(
    name: str, loose: int, fix: str, tmp_path: Path
) -> None:
    home = tmp_path / ".agentos"
    home.mkdir(mode=0o700)
    target = home if name == "." else home / name
    if name != ".":
        target.write_text("x")
    target.chmod(loose)
    (warning,) = prepare_home(home)
    assert str(target) in warning
    assert f"chmod {fix}" in warning
    assert "other users" in warning
    assert mode(target) == loose  # it only warns, it does not change anything


def test_sta_2_a_path_that_is_a_file_is_refused_by_name(tmp_path: Path) -> None:
    (tmp_path / ".agentos").write_text("not a folder")
    with pytest.raises(HomeError, match=r"\.agentos"):
        prepare_home(tmp_path / ".agentos")


# STA 2 and 3: the config file


def test_sta_2_a_config_is_written_private_and_read_back_and_an_absent_one_reads_as_none(
    tmp_path: Path,
) -> None:
    assert read_config(tmp_path) is None
    write_config(tmp_path, 'model = "openai:gpt-test"\n')
    assert read_config(tmp_path) == 'model = "openai:gpt-test"\n'
    assert mode(tmp_path / "config.toml") == 0o600


def test_sta_3_an_existing_config_is_never_replaced(tmp_path: Path) -> None:
    write_config(tmp_path, "first\n")
    with pytest.raises(HomeError, match="already exists"):
        write_config(tmp_path, "second\n")
    assert read_config(tmp_path) == "first\n"


def test_sta_2_a_config_that_cannot_be_read_is_named_without_its_text(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_bytes(b"\xff\xfe not utf8 secret-text")
    with pytest.raises(HomeError) as caught:
        read_config(tmp_path)
    assert "config.toml" in str(caught.value)
    assert "secret-text" not in str(caught.value)
