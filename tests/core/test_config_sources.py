"""Acceptance tests for config lines, runtime records and sources (PLAN CFGX 1, 2, 8)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import ConfigError, Setting, list_settings, parse_config

MODEL = 'model = "ollama:llama3:8b"\n'
KEY_TAILS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=12, max_size=40)


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (MODEL + "max_steps = 0\n", 2),
        (MODEL + "\n# note\n[shell]\ntimeout_secs = 0\n", 5),
        (MODEL + "[shell]\nverbose = true\n", 3),
        (MODEL + "[files]\nallowed = [1]\n", 3),
        (MODEL + "[server]\nlisten = '8.8.8.8'\n", 3),
        ('model = "nonsense"\n', 1),
        (MODEL + '[prices]\n"bad" = { input = -1, output = 1 }\n', 2),
    ],
)
def test_cfgx_3_every_error_names_its_line(text: str, line: int) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(text)
    assert f"(line {line})" in str(caught.value)


def test_cfgx_3_a_toml_syntax_error_names_its_line() -> None:
    with pytest.raises(ConfigError, match=r"line 2"):
        parse_config(MODEL + "max_steps = @\n")


@given(st.sampled_from(["sk-", "gsk_", "AIza"]), KEY_TAILS)
def test_cfgx_1_a_secret_value_is_refused_with_its_line_and_never_shown(
    prefix: str, tail: str
) -> None:
    key = prefix + tail
    with pytest.raises(ConfigError) as caught:
        parse_config(MODEL + f'\n[secrets]\nopenai = "{key}"\n')
    assert "(line 4)" in str(caught.value)
    assert "secrets.openai" in str(caught.value)
    assert key not in str(caught.value)
    assert tail not in str(caught.value)


@pytest.mark.parametrize("name", ["devices", "tokens", "fingerprints", "audit", "logs"])
def test_cfgx_8_a_runtime_record_in_the_file_is_an_error_naming_its_line(name: str) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(MODEL + f'\n[{name}]\nwatch = "x"\n')
    assert "(line 3)" in str(caught.value)
    assert name in str(caught.value)
    assert "database" in str(caught.value)


def test_cfgx_8_a_runtime_record_as_a_plain_key_is_refused_too() -> None:
    with pytest.raises(ConfigError, match=r"tokens.*\(line 2\)"):
        parse_config(MODEL + "tokens = []\n")


def by_name(settings: tuple[Setting, ...]) -> dict[str, Setting]:
    return {s.name: s for s in settings}


def test_cfgx_2_each_setting_says_whether_it_came_from_the_file_or_is_the_default() -> None:
    found = by_name(list_settings(MODEL + "max_steps = 30\n[shell]\ntimeout_secs = 90\n"))
    assert (found["model"].value, found["model"].source) == ('"ollama:llama3:8b"', "file")
    assert (found["max_steps"].value, found["max_steps"].source) == ("30", "file")
    assert (found["shell.timeout_secs"].value, found["shell.timeout_secs"].source) == ("90", "file")
    assert (found["shell.enabled"].value, found["shell.enabled"].source) == ("true", "default")
    assert found["server.port"].source == "default"
    assert found["files.allowed"].value == "[]"


def test_cfgx_2_with_no_file_every_setting_is_a_default() -> None:
    settings = list_settings(None)
    assert settings
    assert {s.source for s in settings} == {"default"}


def test_cfgx_2_secrets_and_prices_are_listed_by_name_from_the_file() -> None:
    text = (
        MODEL
        + '[secrets]\nopenai = "MY_OPENAI_KEY"\n'
        + "[prices]\n"
        + '"openai:gpt-4.1" = { input = 0.4, output = 1.6 }\n'
        + '[files]\nallowed = ["/a", "/b"]\n'
    )
    found = by_name(list_settings(text))
    assert found["secrets.openai"] == Setting("secrets.openai", '"MY_OPENAI_KEY"', "file")
    assert found["prices.openai:gpt-4.1.input"] == Setting(
        "prices.openai:gpt-4.1.input", "0.4", "file"
    )
    assert found["files.allowed"].value == '["/a", "/b"]'


def test_cfgx_8_runtime_records_are_never_listed() -> None:
    sections = {s.name.split(".")[0] for s in list_settings(MODEL)}
    assert not sections & {"devices", "tokens", "fingerprints", "audit", "logs"}


def test_cfgx_2_an_invalid_file_is_not_listed() -> None:
    with pytest.raises(ConfigError):
        list_settings(MODEL + "max_steps = 0\n")


def test_cfgx_2_a_false_setting_is_shown_as_false() -> None:
    found = by_name(list_settings(MODEL + "[shell]\nenabled = false\n"))
    assert found["shell.enabled"] == Setting("shell.enabled", "false", "file")


def test_cfgx_2_text_values_are_shown_as_written_not_as_escapes() -> None:
    found = by_name(list_settings(MODEL + '[files]\nallowed = ["/caf\u00e9"]\n'))
    assert found["files.allowed"].value == '["/caf\u00e9"]'


def test_cfgx_1_a_secret_inside_a_table_entry_names_the_entry_line() -> None:
    text = MODEL + '[prices]\n"openai:gpt" = { input = "sk-abcdefghijklmnop", output = 1 }\n'
    with pytest.raises(ConfigError, match=r"\(line 3\)"):
        parse_config(text)


def test_cfgx_1_a_secret_under_a_key_starting_with_x_is_named_in_full() -> None:
    with pytest.raises(ConfigError, match=r"^Xray: .*\(line 2\)"):
        parse_config(MODEL + 'Xray = "sk-abcdefghijklmnop"\n')


def test_cfgx_8_a_runtime_record_nested_in_a_section_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"server\.devices: .*database.*\(line 3\)"):
        parse_config(MODEL + "[server]\n[server.devices]\nphone = 1\n")
