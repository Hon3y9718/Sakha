"""Acceptance tests for the AgentOS folder (docs/PLAN.md, STA 2)."""

import stat
from pathlib import Path

import pytest

from agentos.cli.home import (
    HomeError,
    add_allowed_domain,
    add_allowed_folder,
    add_connector_host,
    add_trusted_command,
    mark_defaults_applied,
    mark_workspace_created,
    prepare_home,
    read_config,
    resolve_home,
    set_default_model,
    write_config,
)
from agentos.core.config import parse_config
from agentos.core.models import ModelSpec, Provider
from agentos.core.settings import differences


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


# NET 9: adding an address to the config without disturbing anything else


BASE = 'model = "openai:gpt-test"\n'


def config_with(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text)
    path.chmod(0o600)
    return path


def test_net_9_a_missing_shell_table_is_created_and_everything_above_it_is_untouched(
    tmp_path: Path,
) -> None:
    original = BASE + '# my notes\n[files]\nallowed = ["~/work"]\n'
    path = config_with(tmp_path, original)
    assert add_allowed_domain(tmp_path, "api.example.com:443") is True
    result = path.read_text()
    assert result.startswith(original)
    assert parse_config(result).shell.allowed_domains == ("api.example.com:443",)


def test_net_9_a_shell_table_without_the_list_gets_it_and_keeps_its_other_settings(
    tmp_path: Path,
) -> None:
    path = config_with(
        tmp_path, BASE + "[shell]\n# how long\ntimeout_secs = 30\n[files]\nallowed = []\n"
    )
    assert add_allowed_domain(tmp_path, "example.com") is True
    config = parse_config(path.read_text())
    assert config.shell.allowed_domains == ("example.com",)
    assert config.shell.timeout_secs == 30
    assert "# how long" in path.read_text()


@pytest.mark.parametrize(
    "written",
    [
        'allowed_domains = ["a.example"]  # one line',
        'allowed_domains = [\n  "a.example", # the first\n  # a note between\n]',
        "allowed_domains = []",
    ],
)
def test_net_9_a_list_written_any_way_keeps_its_comments_and_gains_one_entry(
    written: str, tmp_path: Path
) -> None:
    path = config_with(tmp_path, BASE + f"[shell]\n{written}\n[files]\nallowed = []\n")
    add_allowed_domain(tmp_path, "new.example")
    result = path.read_text()
    assert parse_config(result).shell.allowed_domains[-1] == "new.example"
    for comment in ("# one line", "# the first", "# a note between"):
        assert (comment in result) == (comment in written)
    assert result.endswith("[files]\nallowed = []\n")


def test_net_9_an_address_already_there_changes_nothing_and_says_so(tmp_path: Path) -> None:
    text = BASE + '[shell]\nallowed_domains = ["a.example"]\n'
    path = config_with(tmp_path, text)
    assert add_allowed_domain(tmp_path, "a.example") is False
    assert path.read_text() == text


@pytest.mark.parametrize("pattern", ["*.example.com", "*", "", "has space.example", "a\nb.example"])
def test_net_9_only_an_exact_address_can_be_added_and_a_refusal_leaves_the_file_alone(
    pattern: str, tmp_path: Path
) -> None:
    path = config_with(tmp_path, BASE)
    with pytest.raises(HomeError):
        add_allowed_domain(tmp_path, pattern)
    assert path.read_text() == BASE


def test_net_9_a_config_that_is_already_invalid_or_missing_is_refused_and_left_alone(
    tmp_path: Path,
) -> None:
    assert add_allowed_domain(tmp_path, "a.example")
    created = tmp_path / "config.toml"
    assert stat.S_IMODE(created.stat().st_mode) == 0o600
    config = parse_config(created.read_text())
    assert config.shell.allowed_domains == ("a.example",)
    assert [name for name, _, _ in differences(config)] == ["shell.allowed_domains"]
    created.unlink()
    broken = config_with(tmp_path, "this is [not toml")
    with pytest.raises(HomeError):
        add_allowed_domain(tmp_path, "a.example")
    assert broken.read_text() == "this is [not toml"
    wrong = config_with(tmp_path, BASE + '[shell]\ntimeout_secs = "slow"\n')
    with pytest.raises(HomeError):
        add_allowed_domain(tmp_path, "a.example")
    assert "slow" in wrong.read_text()


def test_net_9_the_file_stays_private_and_no_temporary_file_is_left(tmp_path: Path) -> None:
    path = config_with(tmp_path, BASE)
    path.chmod(0o644)  # a loose file is written back private
    add_allowed_domain(tmp_path, "a.example")
    assert mode(path) == 0o600
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["config.toml"]


def test_net_9_text_in_comments_that_is_not_ascii_survives(tmp_path: Path) -> None:
    path = config_with(tmp_path, "# café 日本\n" + BASE)
    add_allowed_domain(tmp_path, "a.example")
    assert path.read_text().startswith("# café 日本\n")


def test_net_9_a_folder_that_cannot_be_written_to_gives_an_error_and_leaves_the_file_alone(
    tmp_path: Path,
) -> None:
    path = config_with(tmp_path, BASE)
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(HomeError, match="cannot write"):
            add_allowed_domain(tmp_path, "a.example")
    finally:
        tmp_path.chmod(0o700)
    assert path.read_text() == BASE
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["config.toml"]


# MODEL 10: saving the default model


def test_model_10_the_model_line_is_replaced_and_comments_and_other_settings_survive(
    tmp_path: Path,
) -> None:
    config_with(tmp_path, '# my notes\nmodel = "openai:gpt-test"  # the default\nmax_steps = 7\n')
    set_default_model(tmp_path, ModelSpec(Provider.GEMINI, "gemini-2.5-flash"))
    text = (tmp_path / "config.toml").read_text()
    assert "# my notes" in text
    assert "# the default" in text
    config = parse_config(text)
    assert config.model == ModelSpec(Provider.GEMINI, "gemini-2.5-flash")
    assert config.max_steps == 7


def test_model_10_with_no_config_one_is_created_private_with_just_the_model(
    tmp_path: Path,
) -> None:
    set_default_model(tmp_path, ModelSpec(Provider.TOGETHER, "deepseek-ai/DeepSeek-V4.1-Flash"))
    path = tmp_path / "config.toml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert parse_config(path.read_text()).model.provider is Provider.TOGETHER


def test_model_10_a_config_that_is_already_invalid_is_left_alone_and_refused(
    tmp_path: Path,
) -> None:
    path = config_with(tmp_path, 'model = "openai:m"\nmax_steps = "lots"\n')
    with pytest.raises(HomeError):
        set_default_model(tmp_path, ModelSpec(Provider.GEMINI, "gemini-2.5-flash"))
    assert path.read_text() == 'model = "openai:m"\nmax_steps = "lots"\n'
    assert not list(tmp_path.glob("*.new"))


# ASK 5 and 12: adding a trusted shell command


def test_ask_5_a_command_is_added_to_the_trusted_list_and_the_rest_of_the_file_stays(
    tmp_path: Path,
) -> None:
    original = BASE + '# my notes\n[shell]\ntrusted = ["make"]  # mine\n[files]\nallowed = []\n'
    path = config_with(tmp_path, original)
    assert add_trusted_command(tmp_path, "git add") is True
    result = path.read_text()
    assert parse_config(result).shell.trusted == ("make", "git add")
    assert "# my notes" in result
    assert "# mine" in result
    assert add_trusted_command(tmp_path, "git add") is False
    assert path.read_text() == result


def test_ask_12_a_command_that_is_not_a_short_plain_name_is_refused_and_the_file_left_alone(
    tmp_path: Path,
) -> None:
    path = config_with(tmp_path, BASE)
    with pytest.raises(HomeError):
        add_trusted_command(tmp_path, "rm -rf /; x")
    assert path.read_text() == BASE


# WIZ 5


def test_wiz_5_an_allowed_folder_is_added_keeping_comments_and_never_twice(
    tmp_path: Path,
) -> None:
    path = config_with(tmp_path, BASE + "# my notes\n[files]\nallowed = []  # none yet\n")
    assert add_allowed_folder(tmp_path, "/work/code") is True
    result = path.read_text()
    assert parse_config(result).files.allowed == ("/work/code",)
    assert "# my notes" in result
    assert "# none yet" in result
    assert add_allowed_folder(tmp_path, "/work/code") is False
    assert path.read_text() == result


def test_wiz_5_a_folder_the_config_would_refuse_leaves_the_file_alone(tmp_path: Path) -> None:
    path = config_with(tmp_path, BASE)
    with pytest.raises(HomeError):
        add_allowed_folder(tmp_path, "bad\x00name")
    assert path.read_text() == BASE


def test_acd_2_marking_the_workspace_or_defaults_on_a_fresh_home_writes_the_full_default_file(
    tmp_path: Path,
) -> None:
    mark_workspace_created(tmp_path)
    mark_defaults_applied(tmp_path)
    text = (tmp_path / "config.toml").read_text()
    assert stat.S_IMODE((tmp_path / "config.toml").stat().st_mode) == 0o600
    assert "config_version" in text
    assert "[shell]" in text
    access = parse_config(text).access
    assert access.workspace_created is True
    assert access.defaults_applied is True


def test_model_10_a_model_set_on_a_fresh_home_comes_with_the_complete_default_file(
    tmp_path: Path,
) -> None:
    set_default_model(tmp_path, ModelSpec(Provider.GEMINI, "gemini-2.5-flash"))
    text = (tmp_path / "config.toml").read_text()
    assert "config_version" in text
    assert "[shell]" in text
    assert parse_config(text).model == ModelSpec(Provider.GEMINI, "gemini-2.5-flash")


@pytest.mark.parametrize("folder", ["/", "/etc", "/home/user/.ssh", "AGENTOS_HOME"])
def test_acd_9_a_folder_that_may_never_be_allowed_is_not_written_to_the_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str
) -> None:
    monkeypatch.setenv("HOME", "/home/user")
    path = config_with(tmp_path, BASE)
    with pytest.raises(HomeError):
        add_allowed_folder(tmp_path, str(tmp_path) if folder == "AGENTOS_HOME" else folder)
    assert path.read_text() == BASE


# KH 3: adding a host to one connector


NOTES = '[connectors.mcp.notes]\ncommand = ["server"]\n'
TWO = NOTES + '\n[connectors.mcp.other]\ncommand = ["server"]\nhosts = ["x.example"]\n'


def hosts_of(path: Path, name: str) -> tuple[str, ...]:
    return parse_config(path.read_text()).connectors.mcp[name].hosts


def test_kh_3_a_connector_without_hosts_gets_the_list_and_the_rest_is_untouched(
    tmp_path: Path,
) -> None:
    original = BASE + "# mine\n" + TWO + "[files]\nallowed = []\n"
    path = config_with(tmp_path, original)
    assert add_connector_host(tmp_path, "notes", "cdn.example.com:443") is True
    assert hosts_of(path, "notes") == ("cdn.example.com:443",)
    assert hosts_of(path, "other") == ("x.example",)
    result = path.read_text()
    assert result.replace('hosts = ["cdn.example.com:443"]\n', "") == original
    assert mode(path) == 0o600


@pytest.mark.parametrize(
    "written",
    ['hosts = ["a.example"]  # one line', 'hosts = [\n  "a.example", # first\n]'],
)
def test_kh_3_an_existing_list_keeps_its_comments_and_gains_the_host(
    written: str, tmp_path: Path
) -> None:
    path = config_with(tmp_path, BASE + NOTES + written + "\n" + "[files]\nallowed = []\n")
    assert add_connector_host(tmp_path, "notes", "new.example") is True
    assert hosts_of(path, "notes") == ("a.example", "new.example")
    assert ("# one line" in path.read_text()) == ("# one line" in written)
    assert path.read_text().endswith("[files]\nallowed = []\n")


def test_kh_3_a_host_already_there_changes_nothing_and_says_so(tmp_path: Path) -> None:
    text = BASE + NOTES + 'hosts = ["a.example"]\n'
    path = config_with(tmp_path, text)
    assert add_connector_host(tmp_path, "notes", "a.example") is False
    assert path.read_text() == text


@pytest.mark.parametrize("host", ["*.example.com", "*", "", "has space.example", "a\nb.example"])
def test_kh_3_only_an_exact_host_is_added_and_a_refusal_leaves_the_file_alone(
    host: str, tmp_path: Path
) -> None:
    path = config_with(tmp_path, BASE + NOTES)
    with pytest.raises(HomeError):
        add_connector_host(tmp_path, "notes", host)
    assert path.read_text() == BASE + NOTES


def test_kh_3_an_unknown_connector_or_a_broken_config_is_refused_and_left_alone(
    tmp_path: Path,
) -> None:
    with pytest.raises(HomeError, match=r"config\.toml"):
        add_connector_host(tmp_path, "notes", "a.example")
    path = config_with(tmp_path, BASE + NOTES)
    with pytest.raises(HomeError):
        add_connector_host(tmp_path, "missing", "a.example")
    assert path.read_text() == BASE + NOTES
    path.write_text("this is [not toml")
    with pytest.raises(HomeError):
        add_connector_host(tmp_path, "notes", "a.example")
    assert path.read_text() == "this is [not toml"


def test_kh_3_a_loose_file_is_written_back_private_with_no_temporary_file(
    tmp_path: Path,
) -> None:
    path = config_with(tmp_path, BASE + NOTES)
    path.chmod(0o644)
    add_connector_host(tmp_path, "notes", "a.example")
    assert mode(path) == 0o600
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["config.toml"]
