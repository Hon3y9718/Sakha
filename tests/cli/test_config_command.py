"""Acceptance tests for `agentos config show`, `path` and `validate` (PLAN CFGX 1-3, 8)."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.commands import USAGE
from agentos.cli.usage import command_usage
from tests.support.terminal import CONFIG, KEY, Terminal, configured

FILE_KEY_TAILS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=12, max_size=40)


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(p.relative_to(root)): (p.read_bytes() if p.is_file() else b"", p.stat().st_mode)
        for p in sorted(root.rglob("*"))
    }


def test_cfgx_2_show_lists_each_setting_with_its_value_and_source(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\nmax_steps = 30\n')
    assert term.run("config", "show") == 0
    shown = "\n".join(term.out)
    assert 'model = "openai:gpt-test"  (file)' in shown
    assert "max_steps = 30  (file)" in shown
    assert "shell.timeout_secs = 60  (default)" in shown


def test_cfgx_2_show_reports_the_settings_the_environment_gives(tmp_path: Path) -> None:
    term = configured(tmp_path, AGENTOS_LOG="debug")
    assert term.run("config", "show") == 0
    shown = "\n".join(term.out)
    assert "log_level = debug  (environment)" in shown
    assert f"home = {term.agentos}  (default)" in shown
    other = tmp_path / "elsewhere"
    term.environ["AGENTOS_HOME"] = str(other)
    term.out.clear()
    assert term.run("config", "show") == 0
    assert f"home = {other}  (environment)" in "\n".join(term.out)


def test_cfgx_2_show_with_no_file_lists_defaults_and_creates_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("config", "show") == 0
    assert "(file)" not in "\n".join(term.out)
    assert "shell.enabled = true  (default)" in "\n".join(term.out)
    assert not term.agentos.exists()


def test_cfgx_2_show_writes_hiding_characters_out(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n[files]\nallowed = ["/a\\u202eb"]\n')
    assert term.run("config", "show") == 0
    shown = "\n".join(term.out)
    assert "\u202e" not in shown
    assert "\\u{202E}" in shown


def test_cfgx_2_secrets_show_only_their_names(tmp_path: Path) -> None:
    term = configured(tmp_path, CONFIG + '[secrets]\nopenai = "MY_OPENAI_KEY"\n')
    assert term.run("config", "show") == 0
    shown = "\n".join(term.out)
    assert 'secrets.openai = "MY_OPENAI_KEY"  (file)' in shown
    assert KEY not in term.printed


@settings(deadline=None)
@given(FILE_KEY_TAILS, st.sampled_from(["sk-", "gsk_", "AIza", ""]))
def test_cfgx_2_no_secret_ever_appears_in_show_or_validate(tail: str, prefix: str) -> None:
    secret = prefix + tail
    with tempfile.TemporaryDirectory() as root:
        term = configured(Path(root), CONFIG + '[secrets]\nopenai = "OPENAI_API_KEY"\n')
        term.environ["OPENAI_API_KEY"] = secret
        term.keychain.items[("agentos", "OPENAI_API_KEY")] = secret
        for command in ("show", "validate"):
            term.run("config", command)
        assert secret not in term.printed
        assert tail not in term.printed
        assert not term.keychain.calls


@given(FILE_KEY_TAILS, st.sampled_from(["sk-", "gsk_", "AIza"]))
def test_cfgx_1_a_secret_in_the_file_is_refused_with_its_line_and_no_value(
    tail: str, prefix: str
) -> None:
    secret = prefix + tail
    with tempfile.TemporaryDirectory() as root:
        term = configured(
            Path(root), f'model = "openai:gpt-test"\n[secrets]\nopenai = "{secret}"\n'
        )
        for command in ("show", "validate"):
            assert term.run("config", command) != 0
        assert "line 3" in term.printed
        assert secret not in term.printed
        assert tail not in term.printed


def test_cfgx_3_validate_says_ok_and_changes_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    before = snapshot(tmp_path)
    assert term.run("config", "validate") == 0
    assert term.out
    assert "valid" in term.out[0]
    assert snapshot(tmp_path) == before


def test_cfgx_3_validate_names_the_line_of_each_error_and_exits_1(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n\nmax_steps = 0\nbogus = 1\n')
    before = snapshot(tmp_path)
    assert term.run("config", "validate") == 1
    assert "max_steps" in term.printed
    assert "(line 3)" in term.printed
    assert "(line 4)" in term.printed
    assert snapshot(tmp_path) == before


def test_cfgx_3_show_of_a_bad_file_names_the_line_and_changes_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\nmax_steps = 0\n')
    before = snapshot(tmp_path)
    assert term.run("config", "show") == 1
    assert "(line 2)" in term.printed
    assert snapshot(tmp_path) == before


def test_cfgx_3_commands_keep_a_loose_file_mode_and_make_no_network_call(tmp_path: Path) -> None:
    term = configured(tmp_path)
    (term.agentos / "config.toml").chmod(0o644)
    before = snapshot(tmp_path)
    for command in ("show", "validate", "path"):
        term.run("config", command)
    assert snapshot(tmp_path) == before
    assert term.transport.sent == []


def test_cfgx_3_validate_with_no_file_says_so_and_creates_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("config", "validate") == 0
    assert "no config file" in term.out[0]
    assert not term.agentos.exists()


def test_cfgx_3_path_prints_the_file_and_creates_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("config", "path") == 0
    assert term.out == [str(term.agentos / "config.toml")]
    assert not term.agentos.exists()


def test_cfgx_3_path_follows_agentos_home(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    term.environ["AGENTOS_HOME"] = str(tmp_path / "x")
    assert term.run("config", "path") == 0
    assert term.out == [str(tmp_path / "x" / "config.toml")]


def test_cfgx_8_a_runtime_section_is_an_error_naming_its_line(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n[devices]\nphone = "x"\n')
    assert term.run("config", "validate") == 1
    assert "devices" in term.printed
    assert "(line 2)" in term.printed


def test_cfgx_8_show_never_lists_runtime_records(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("config", "show") == 0
    names = {line.split(" =")[0].split(".")[0] for line in term.out}
    assert not names & {"devices", "tokens", "fingerprints", "audit", "logs"}


def test_cfgx_3_error_text_is_escaped_for_display(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n"a\\u202eb" = 1\n')
    assert term.run("config", "validate") == 1
    assert "\u202e" not in term.printed


@pytest.mark.parametrize(
    "argv",
    [["config"], ["config", "bogus"], ["config", "show", "x"], ["config", "set", "a", "b"]],
)
def test_cfgx_3_other_config_arguments_print_the_usage(argv: list[str], tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert command_usage("config") in term.err
    assert USAGE not in "\n".join(term.err)
    assert not term.agentos.exists()


def test_cfgx_3_help_lists_the_config_commands() -> None:
    for command in ("config show", "config path", "config validate"):
        assert command in USAGE
