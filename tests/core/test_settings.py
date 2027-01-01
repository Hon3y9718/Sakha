"""Acceptance tests for the settings registry and the default config text (PLAN 20: SET 2, 6, 7)."""

import tomllib
from collections.abc import Iterator
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel

from agentos.core.config import Config, ConfigError, parse_config
from agentos.core.models import SUGGESTED_MODELS, ModelSpec, Provider
from agentos.core.settings import (
    REGISTRY,
    SettingError,
    default_config_text,
    default_model,
    differences,
    entry,
    parse_value,
    settable_names,
)

MODEL = 'model = "ollama:llama3:8b"\n'
DEFAULT = 'model = "ollama:llama3.1:8b"\n'
KEY_PREFIXES = ("sk-", "gsk_", "AIza")


def field_paths(model: type[BaseModel], prefix: str = "") -> Iterator[str]:
    for name, field in model.model_fields.items():
        sub = field.annotation
        if isinstance(sub, type) and issubclass(sub, BaseModel):
            yield from field_paths(sub, f"{prefix}{name}.")
        else:
            yield f"{prefix}{name}"


def covered(path: str) -> bool:
    return any(path == e.name or path.startswith(e.name + ".") for e in REGISTRY)


def toml_for(name: str, text: str) -> str:
    head, _, key = name.rpartition(".")
    line = f"{key} = {text}\n"
    return MODEL + line if not head else MODEL + f"[{head}]\n{line}"


def accepted_by_config(name: str, text: str) -> bool:
    try:
        parse_config(toml_for(name, text))
    except ConfigError:
        return False
    return True


def accepted_by_registry(name: str, text: str) -> bool:
    try:
        parse_value(name, text)
    except SettingError:
        return False
    return True


# SET-7: the registry covers the config


def test_set_7_every_config_field_has_a_registry_entry() -> None:
    missing = [p for p in field_paths(Config) if not covered(p)]
    assert missing == []


def test_set_7_every_registry_entry_names_a_config_field() -> None:
    paths = list(field_paths(Config))
    unknown = [
        e.name
        for e in REGISTRY
        if not any(p == e.name or p.startswith(e.name + ".") for p in paths)
    ]
    assert unknown == []
    assert len({e.name for e in REGISTRY}) == len(REGISTRY)


def test_set_7_each_entry_has_a_one_line_description() -> None:
    for e in REGISTRY:
        assert e.description
        assert "\n" not in e.description


def test_set_7_tiers_follow_the_design() -> None:
    widens = {
        "files.allowed", "shell.trusted", "shell.allowed_domains", "shell.read_only",
        "shell.path", "shell.enabled", "policy.always_risky", "policy.trusted_external",
        "connectors", "grants", "orders.enabled", "skills.folders",
    }  # fmt: skip
    assert {e.name for e in REGISTRY if e.tier == "widens"} == widens
    assert {e.name for e in REGISTRY if e.tier == "secret"} == {"secrets"}
    assert {e.name for e in REGISTRY if e.console_only} == {
        "server.listen",
        "server.public_url",
        "mode",
        "mcp.server",
    }
    assert entry("model").tier == "plain"
    assert entry("server.daily_token_budget").tier == "plain"


def test_set_7_applies_now_or_after_a_restart() -> None:
    now = {
        "model", "max_steps", "max_output_tokens", "server.daily_token_budget",
        "server.daily_spend_limit_usd", "prices", "server.approval_timeout_secs",
        "orders.catch_up_minutes", "orders.min_interval_minutes", "orders.max_parallel",
        "orders.daily_token_budget", "orders.approval_wait_minutes",
    }  # fmt: skip
    assert {e.name for e in REGISTRY if e.applies_now} == now


def test_set_7_only_plain_settings_that_may_be_typed_are_settable() -> None:
    names = settable_names()
    assert "model" in names
    assert "server.daily_spend_limit_usd" in names
    assert "server.port" in names
    refused = (
        "secrets", "files.allowed", "shell.trusted", "server.listen", "mode", "config_version",
        "prices", "connectors", "grants", "policy.always_risky",
    )  # fmt: skip
    for name in refused:
        assert name not in names
    assert all(entry(n).tier == "plain" for n in names)


def test_set_7_an_unknown_name_is_refused() -> None:
    with pytest.raises(SettingError, match="no setting called"):
        parse_value("server.nope", "1")
    with pytest.raises(SettingError, match="no setting called"):
        entry("server.nope")


# SET-7: one check for every channel


def test_set_7_values_are_read_by_their_kind() -> None:
    assert parse_value("max_steps", "30") == 30
    assert parse_value("shell.enabled", "false") is False
    assert parse_value("server.daily_spend_limit_usd", "2.50") == Decimal("2.50")
    assert parse_value("server.daily_spend_limit_usd", "2") == Decimal(2)
    assert parse_value("model", "openai:gpt-4.1") == ModelSpec.parse("openai:gpt-4.1")
    assert parse_value("shell.path", "/usr/bin:/bin") == "/usr/bin:/bin"


def test_set_7_a_decimal_keeps_its_digits() -> None:
    assert parse_value("server.daily_spend_limit_usd", "0.1") == Decimal("0.1")


@pytest.mark.parametrize(
    ("name", "text", "words"),
    [
        ("max_steps", "many", "whole number"),
        ("max_steps", "2.5", "whole number"),
        ("max_steps", "0", "greater than or equal to 1"),
        ("shell.enabled", "yes", "true or false"),
        ("server.daily_spend_limit_usd", "lots", "number"),
        ("server.daily_spend_limit_usd", "-1", "greater than or equal to 0"),
        ("model", "nonsense", "provider:model"),
    ],
)
def test_set_7_a_bad_value_gets_a_clear_message_without_the_value(
    name: str, text: str, words: str
) -> None:
    with pytest.raises(SettingError, match=words) as caught:
        parse_value(name, text)
    assert "zz-secret" not in str(caught.value)


def test_set_7_an_error_never_repeats_the_typed_value() -> None:
    for name in ("max_steps", "shell.enabled", "server.daily_spend_limit_usd", "model", "mode"):
        with pytest.raises(SettingError) as caught:
            parse_value(name, "zz-secret")
        assert "zz-secret" not in str(caught.value)


def test_set_7_a_secret_a_list_or_a_read_only_setting_cannot_be_typed() -> None:
    for name in ("secrets", "prices", "config_version", "connectors"):
        with pytest.raises(SettingError, match="cannot be changed"):
            parse_value(name, "1")


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_set_7_integer_settings_agree_with_the_config_check(n: int) -> None:
    for name in (
        "max_steps", "max_output_tokens", "server.port", "server.daily_token_budget",
        "files.max_read_bytes", "orders.max_parallel", "skills.warn_above",
    ):  # fmt: skip
        assert accepted_by_registry(name, str(n)) == accepted_by_config(name, str(n))


@given(st.decimals(allow_nan=True, allow_infinity=True, places=3))
def test_set_7_the_dollar_limit_agrees_with_the_config_check(d: Decimal) -> None:
    text = str(d).lower().replace("snan", "nan")
    name = "server.daily_spend_limit_usd"
    assert accepted_by_registry(name, text) == accepted_by_config(name, text)


@given(st.sampled_from(["true", "false", "True", "1", "0", '"true"', "yes", ""]))
def test_set_7_flags_agree_with_the_config_check(text: str) -> None:
    for name in ("shell.enabled", "server.start_with_chat", "orders.enabled"):
        assert accepted_by_registry(name, text) == accepted_by_config(name, text)


# SET-9 (core half): differences from the defaults


def test_set_7_nothing_differs_on_a_default_config() -> None:
    assert differences(parse_config(DEFAULT)) == []


def test_set_7_a_changed_setting_is_listed_with_its_default() -> None:
    config = parse_config(
        DEFAULT + "max_steps = 30\n[server]\ndaily_spend_limit_usd = 2.5\nport = 9000\n"
    )
    assert differences(config) == [
        ("max_steps", "30", "20"),
        ("server.port", "9000", "8765"),
        ("server.daily_spend_limit_usd", "2.5", "not set"),
    ]


def test_set_7_a_model_other_than_the_providers_default_differs() -> None:
    config = parse_config('model = "openai:gpt-4.1"\n')
    assert differences(config) == [("model", '"openai:gpt-4.1"', '"openai:gpt-4.1-mini"')]


# SET-2 and SET-6: the file AgentOS writes


@given(st.sampled_from(list(Provider)))
def test_set_2_the_default_file_parses_and_matches_the_defaults(provider: Provider) -> None:
    text = default_config_text(provider)
    config = parse_config(text)
    assert differences(config) == []
    assert config.config_version == 1
    assert config.model == default_model(provider)


@given(st.sampled_from(list(Provider)))
def test_set_6_the_default_model_is_the_first_suggested_name(provider: Provider) -> None:
    assert default_model(provider) == ModelSpec(provider, SUGGESTED_MODELS[provider][0])
    assert f'model = "{provider.value}:{SUGGESTED_MODELS[provider][0]}"' in default_config_text(
        provider
    )


@given(st.sampled_from(list(Provider)))
def test_set_2_the_default_file_has_no_key_secret_or_price(provider: Provider) -> None:
    text = default_config_text(provider)
    assert not any(prefix in text for prefix in KEY_PREFIXES)
    data = tomllib.loads(text)
    assert data["prices"] == {}
    assert data["secrets"] == {}
    assert "daily_spend_limit_usd" not in data["server"]
    for table in ("files", "shell", "policy"):
        assert not data[table].get("allowed")
    assert data["shell"]["trusted"] == []
    assert data["shell"]["allowed_domains"] == []
    assert data["connectors"] == {"mcp": {}}
    assert data["grants"] == {}


@given(st.sampled_from(list(Provider)))
def test_set_2_the_default_file_shows_every_section_empty_where_nothing_is_set(
    provider: Provider,
) -> None:
    text = default_config_text(provider)
    data = tomllib.loads(text)
    assert data["grants"] == {}
    assert data["connectors"] == {"mcp": {}}
    assert data["secrets"] == {}
    assert data["prices"] == {}
    assert data["policy"] == {"always_risky": [], "trusted_external": []}
    assert data["files"]["allowed"] == []
    assert data["shell"]["trusted"] == []
    assert data["shell"]["allowed_domains"] == []
    assert data["shell"]["read_only"] == ["~/.cargo/bin", "~/.rustup"]
    assert data["skills"]["folders"] == []
    assert "\n# daily_spend_limit_usd = 1.00\n" in text
    for header in ("[grants]", "[connectors]", "[connectors.mcp]", "[secrets]", "[prices]"):
        assert f"\n{header}\n" in text
    for name in ("always_risky", "trusted_external"):
        assert f"{name} = []" in text
    assert not any(prefix in text for prefix in KEY_PREFIXES)


def test_set_2_the_file_lists_every_plain_setting_with_a_comment() -> None:
    text = default_config_text(Provider.OPENAI)
    lines = text.splitlines()
    for name in settable_names():
        if name == "server.daily_spend_limit_usd":
            continue
        key = name.rpartition(".")[2]
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{key} = "))
        assert lines[index - 1].startswith("# ")
    assert "# daily_spend_limit_usd = " in text
    assert '\n[prices]\n# "provider:model" = ' in text
    assert "config_version = 1" in lines
    assert "start_with_chat = true" in lines
    assert "daily_token_budget = 500000" in lines


def test_set_7_a_list_is_typed_as_comma_separated_names() -> None:
    assert parse_value("skills.only", "a-b, c") == ("a-b", "c")
    assert parse_value("skills.only", "") == ()
    assert parse_value("shell.trusted", "pytest,git add") == ("pytest", "git add")


def test_set_7_a_flag_is_not_a_number_and_a_number_is_not_a_flag() -> None:
    with pytest.raises(SettingError, match="whole number"):
        parse_value("max_steps", "true")
    with pytest.raises(SettingError, match="true or false"):
        parse_value("shell.enabled", "1")
    with pytest.raises(SettingError, match="number like"):
        parse_value("server.daily_spend_limit_usd", "true")


def test_set_7_a_message_from_the_config_check_is_shown_plainly() -> None:
    with pytest.raises(SettingError) as caught:
        parse_value("server.listen", "0.0.0.0")
    assert str(caught.value).startswith("server.listen: must be a loopback")


def test_prx_4_the_public_address_is_console_only() -> None:
    assert entry("server.public_url").console_only
    assert "server.public_url" not in settable_names()
