"""Acceptance tests for config parsing (docs/PLAN.md, CFG 1, 2, 5-10)."""

import contextlib
import re
from decimal import Decimal
from ipaddress import IPv4Network, IPv6Network, ip_address

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import Config, ConfigError, default_secret_name, parse_config
from agentos.core.models import ModelSpec, Provider

FULL = """\
model = "anthropic:claude-sonnet-5-5"
max_steps = 30

[secrets]
anthropic = "ANTHROPIC_API_KEY"
gemini = "GEMINI_API_KEY"

[policy]
always_risky = ["shell"]
trusted_external = ["github"]
"""

MODEL = 'model = "ollama:llama3:8b"\n'


# CFG 1


def test_cfg_1_a_valid_file_gives_typed_settings() -> None:
    config = parse_config(FULL)
    assert config.model == ModelSpec(Provider.ANTHROPIC, "claude-sonnet-5-5")
    assert config.max_steps == 30
    assert config.secrets == {
        Provider.ANTHROPIC: "ANTHROPIC_API_KEY",
        Provider.GEMINI: "GEMINI_API_KEY",
    }
    assert config.policy.always_risky == ("shell",)
    assert config.policy.trusted_external == ("github",)


def test_cfg_1_only_the_model_is_required() -> None:
    config = parse_config(MODEL)
    assert config.model == ModelSpec(Provider.OLLAMA, "llama3:8b")
    assert config.max_steps == 20
    assert config.secrets == {}
    assert config.policy.always_risky == ()
    assert config.policy.trusted_external == ()
    with pytest.raises(ConfigError, match="model"):
        parse_config("")


# CFG 2


@pytest.mark.parametrize(
    ("extra", "path"),
    [
        ('modle = "x"', "modle"),
        ('[policy]\nsafe_tools = ["shell"]', "policy.safe_tools"),
        ('[secrets]\nantropic = "ANTHROPIC_API_KEY"', "secrets.antropic"),
        ("[shell]\nverbose = true", "shell"),  # sections arrive with their features
    ],
)
def test_cfg_2_unknown_keys_are_rejected_and_named(extra: str, path: str) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(MODEL + extra)
    assert path in str(caught.value)


# CFG 5

KEY_PREFIXES = st.sampled_from(["sk-", "gsk_", "AIza"])
KEY_TAILS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=12, max_size=40)
PLACES = st.sampled_from(
    [
        ('model = "{key}"\n', "model"),
        (MODEL + '[secrets]\nanthropic = "{key}"\n', "secrets.anthropic"),
        (MODEL + '[policy]\nalways_risky = ["{key}"]\n', "policy.always_risky"),
    ]
)


@given(KEY_PREFIXES, KEY_TAILS, PLACES)
def test_cfg_5_a_value_that_looks_like_a_secret_is_rejected_without_being_printed(
    prefix: str, tail: str, place: tuple[str, str]
) -> None:
    template, path = place
    key = prefix + tail
    with pytest.raises(ConfigError) as caught:
        parse_config(template.format(key=key))
    assert path in str(caught.value)
    assert key not in str(caught.value)
    assert tail not in str(caught.value)


def test_cfg_5_a_secrets_value_must_be_an_environment_variable_name() -> None:
    with pytest.raises(ConfigError, match=r"secrets\.openai") as caught:
        parse_config(MODEL + '[secrets]\nopenai = "my-pasted-credential-123"\n')
    assert "my-pasted-credential-123" not in str(caught.value)


# CFG 6


@pytest.mark.parametrize(
    ("text", "path", "value"),
    [
        (MODEL + 'max_steps = "xyzzy"', "max_steps", "xyzzy"),
        (MODEL + "max_steps = true", "max_steps", "true"),
        (MODEL + "max_steps = 0", "max_steps", None),
        (MODEL + "max_steps = 101", "max_steps", None),
        ('model = "qqqq"', "model", "qqqq"),
        ("model = [", "TOML", None),
    ],
)
def test_cfg_6_invalid_input_names_the_key_and_never_echoes_a_value(
    text: str, path: str, value: str | None
) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(text)
    assert path in str(caught.value)
    if value is not None:
        assert value not in str(caught.value)


LINES = [
    'model = "anthropic:claude-sonnet-5-5"',
    'model = "nonsense"',
    "max_steps = 5",
    "max_steps = 500",
    "[secrets]",
    'anthropic = "ANTHROPIC_API_KEY"',
    'groq = "sk-abcdefghijklmnop"',
    "[policy]",
    'always_risky = ["shell"]',
    'always_risky = "shell"',
    "[files]",
    "[[policy]]",
    "= broken",
]


@given(st.text() | st.lists(st.sampled_from(LINES), max_size=8).map("\n".join))
def test_cfg_any_text_gives_a_config_or_a_config_error(text: str) -> None:
    with contextlib.suppress(ConfigError):
        assert isinstance(parse_config(text), Config)


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ('modle = "x"', "modle"),
        ('[secrets]\nantropic = "ANTHROPIC_API_KEY"', "secrets.antropic"),
        ('[secrets]\nanthropic = "sk-abcdefghijklmnop"', "secrets.anthropic"),
        ('[policy]\nalways_risky = ["gsk_abcdefghijklmnop"]', "policy.always_risky"),
    ],
)
def test_cfg_2_and_5_the_message_starts_with_the_exact_key_path(text: str, path: str) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(MODEL + text)
    assert str(caught.value).startswith(f"{path}:")


# CFG 7


def test_cfg_7_allowed_folders_are_a_list_of_text_and_default_to_none() -> None:
    assert parse_config(MODEL).files.allowed == ()
    config = parse_config(MODEL + '[files]\nallowed = ["~/agentos-work", "/srv/data"]\n')
    assert config.files.allowed == ("~/agentos-work", "/srv/data")


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ('[files]\nallowd = ["/a"]', "files.allowd"),
        ('[files]\nallowed = "/a"', "files.allowed"),
        ('[files]\nallowed = [""]', "files.allowed"),
        ('[files]\nallowed = ["/a\\u0000b"]', "files.allowed"),
        ("[files]\nallowed = [1]", "files.allowed"),
    ],
)
def test_cfg_7_a_bad_files_section_is_rejected_and_named(text: str, path: str) -> None:
    with pytest.raises(ConfigError, match=path.replace(".", r"\.")):
        parse_config(MODEL + text)


# CFG 8


def test_cfg_8_max_read_bytes_has_a_default_and_accepts_both_ends_of_its_range() -> None:
    assert parse_config(MODEL).files.max_read_bytes == 262144
    for size in (1, 4194304):
        assert (
            parse_config(MODEL + f"[files]\nmax_read_bytes = {size}").files.max_read_bytes == size
        )


@pytest.mark.parametrize("value", ["0", "-1", "4194305", '"big"', "true", "1.5"])
def test_cfg_8_any_other_max_read_bytes_is_rejected_and_named(value: str) -> None:
    with pytest.raises(ConfigError, match=r"files\.max_read_bytes"):
        parse_config(MODEL + f"[files]\nmax_read_bytes = {value}")


# CFG 9


def test_cfg_9_shell_settings_have_defaults_and_accept_both_ends_of_their_ranges() -> None:
    shell = parse_config(MODEL).shell
    assert shell.timeout_secs == 60
    assert shell.output_cap_bytes == 16384
    assert shell.allowed_domains == ()
    assert shell.path == "~/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    assert shell.read_only == ("~/.cargo/bin", "~/.rustup")
    custom = parse_config(
        MODEL
        + "[shell]\ntimeout_secs = 3600\noutput_cap_bytes = 1\n"
        + 'allowed_domains = ["example.com", "*.example.org", "api.example.com:443", "localhost"]\n'
        + 'path = "/usr/bin:/bin"\nread_only = []\n'
    ).shell
    assert custom.timeout_secs == 3600
    assert custom.output_cap_bytes == 1
    assert custom.allowed_domains == (
        "example.com",
        "*.example.org",
        "api.example.com:443",
        "localhost",
    )
    assert custom.path == "/usr/bin:/bin"
    assert custom.read_only == ()
    assert parse_config(MODEL + "[shell]\ntimeout_secs = 1\noutput_cap_bytes = 1048576\n").shell


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("timeout_secs = 0", "timeout_secs"),
        ("timeout_secs = 3601", "timeout_secs"),
        ('timeout_secs = "soon"', "timeout_secs"),
        ("timeout_secs = true", "timeout_secs"),
        ("output_cap_bytes = 0", "output_cap_bytes"),
        ("output_cap_bytes = 1048577", "output_cap_bytes"),
        ('allowed_domains = "example.com"', "allowed_domains"),
        ('allowed_domains = [""]', "allowed_domains"),
        ('allowed_domains = ["bad host"]', "allowed_domains"),
        ('allowed_domains = ["https://example.com"]', "allowed_domains"),
        ('allowed_domains = ["example.com/path"]', "allowed_domains"),
        ('path = ""', "path"),
        ("read_only = [1]", "read_only"),
        ('read_only = [""]', "read_only"),
        ("verbose = true", "verbose"),
        ("timout_secs = 5", "timout_secs"),
    ],
)
def test_cfg_9_a_bad_shell_setting_is_rejected_and_named(line: str, key: str) -> None:
    with pytest.raises(ConfigError, match=rf"shell\.{key}"):
        parse_config(MODEL + f"[shell]\n{line}\n")


# CFG 10


def test_cfg_10_the_mode_is_production_unless_development_is_written() -> None:
    assert parse_config(MODEL).mode == "production"
    assert parse_config(MODEL + 'mode = "development"').mode == "development"
    assert parse_config(MODEL + 'mode = "production"').mode == "production"


@pytest.mark.parametrize(
    "line", ['mode = "dev"', 'mode = "Production"', "mode = true", 'mode = ""']
)
def test_cfg_10_any_other_mode_is_rejected_and_named(line: str) -> None:
    with pytest.raises(ConfigError, match="mode"):
        parse_config(MODEL + line)


# SEC 9 and 10: the name a provider's key is looked up under


def test_sec_9_each_provider_has_its_own_default_secret_name_that_is_a_valid_name() -> None:
    names = [default_secret_name(provider) for provider in Provider]
    assert len(set(names)) == len(Provider)
    assert all(re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", name) for name in names)
    assert default_secret_name(Provider.ANTHROPIC) == "ANTHROPIC_API_KEY"
    assert default_secret_name(Provider.DEEPINFRA) == "DEEPINFRA_API_KEY"


# CFG 9 (item 20): the shell can be turned off


def test_cfg_9_the_shell_is_on_by_default_and_can_be_turned_off() -> None:
    assert parse_config(MODEL).shell.enabled is True
    assert parse_config(MODEL + "[shell]\nenabled = false\n").shell.enabled is False


@pytest.mark.parametrize("value", ['"no"', "0", "1", '"false"'])
def test_cfg_9_enabled_must_be_true_or_false(value: str) -> None:
    with pytest.raises(ConfigError, match=r"shell\.enabled"):
        parse_config(MODEL + f"[shell]\nenabled = {value}\n")


# NET 4: how long a blocked-domain question may wait


def test_net_4_the_wait_for_an_answer_is_two_minutes_by_default_and_can_be_changed() -> None:
    assert parse_config(MODEL).shell.domain_approval_timeout_secs == 120
    text = MODEL + "[shell]\ndomain_approval_timeout_secs = 30\n"
    assert parse_config(text).shell.domain_approval_timeout_secs == 30


@pytest.mark.parametrize("value", ["0", "601", "-5", '"30"', "1.5", "true"])
def test_net_4_a_wait_outside_one_to_six_hundred_or_not_a_whole_number_is_named_and_refused(
    value: str,
) -> None:
    with pytest.raises(ConfigError, match=r"shell\.domain_approval_timeout_secs"):
        parse_config(MODEL + f"[shell]\ndomain_approval_timeout_secs = {value}\n")
    assert parse_config(MODEL + "[shell]\ndomain_approval_timeout_secs = 600\n")
    assert parse_config(MODEL + "[shell]\ndomain_approval_timeout_secs = 1\n")


# ASK 6 and 12: saved shell rules


def test_ask_6_saved_shell_rules_default_to_none_and_are_read_from_the_config() -> None:
    assert parse_config(MODEL).shell.trusted == ()
    text = MODEL + '[shell]\ntrusted = ["pytest", "git add", "uv run pytest", "g++ x.y"]\n'
    assert parse_config(text).shell.trusted == ("pytest", "git add", "uv run pytest", "g++ x.y")


@pytest.mark.parametrize(
    "entry",
    [
        '""',
        '" "',
        '"a b c d"',  # too many words
        '"git  add"',  # two spaces
        '" git"',
        '"git add "',
        '"git add\\n"',
        '"-rf"',  # an option, not a command
        '"git -x"',
        '"rm; ls"',
        '"a$b"',
        '"git/add"',
        '"caf\\u00e9"',
        '"a\\u202eb"',
        '"x' + "a" * 64 + '"',  # over 64 characters
        "5",
    ],
)
def test_ask_12_a_malformed_saved_shell_rule_is_refused_when_the_config_is_read(
    entry: str,
) -> None:
    with pytest.raises(ConfigError, match=r"shell\.trusted\.0\b") as caught:
        parse_config(MODEL + f"[shell]\ntrusted = [{entry}]\n")
    assert "\u202e" not in str(caught.value)


# CODE 10


def test_code_10_max_output_tokens_is_4096_unless_written_and_accepts_both_ends() -> None:
    assert parse_config(MODEL).max_output_tokens == 4096
    assert parse_config(MODEL + "max_output_tokens = 1").max_output_tokens == 1
    assert parse_config(MODEL + "max_output_tokens = 32768").max_output_tokens == 32768


@pytest.mark.parametrize("value", ["0", "32769", "true", '"4096"', "4096.5"])
def test_code_10_any_other_max_output_tokens_is_refused_and_named(value: str) -> None:
    parse_config(MODEL + "max_output_tokens = 4096")  # the key itself is known
    with pytest.raises(ConfigError, match="max_output_tokens"):
        parse_config(MODEL + f"max_output_tokens = {value}")


# SRV 20, 24: [prices] and [server]


def test_srv_20_prices_are_read_per_model_in_dollars_per_million_tokens() -> None:
    text = MODEL + '[prices]\n"openai:gpt-4.1-mini" = { input = 0.40, output = 1.60 }\n'
    config = parse_config(text)
    price = config.prices[ModelSpec(Provider.OPENAI, "gpt-4.1-mini")]
    assert (price.input, price.output) == (Decimal("0.40"), Decimal("1.60"))
    assert parse_config(MODEL).prices == {}


@pytest.mark.parametrize(
    "line",
    [
        '"nonsense" = { input = 1, output = 1 }',
        '"openai:gpt-4.1-mini" = { input = -1, output = 1 }',
        '"openai:gpt-4.1-mini" = { input = 1 }',
        '"openai:gpt-4.1-mini" = { input = "cheap", output = 1 }',
        '"openai:gpt-4.1-mini" = { input = inf, output = 1 }',
        '"openai:gpt-4.1-mini" = { input = nan, output = 1 }',
        '"openai:gpt-4.1-mini" = 5',
    ],
)
def test_srv_20_a_bad_price_is_refused_and_the_error_names_prices(line: str) -> None:
    with pytest.raises(ConfigError, match="prices"):
        parse_config(MODEL + f"[prices]\n{line}\n")


def test_srv_20_a_bad_price_error_does_not_echo_the_key_or_value() -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config(MODEL + '[prices]\n"zz-private-name" = { input = "zz-private-value" }\n')
    assert "zz-private" not in str(caught.value)


def test_srv_24_server_settings_have_safe_defaults() -> None:
    server = parse_config(MODEL).server
    assert server.listen == "127.0.0.1"
    assert server.port == 8765
    assert server.daily_spend_limit_usd is None
    assert server.max_running_tasks == 2
    assert server.approval_timeout_secs == 900


def test_srv_24_server_settings_can_be_set() -> None:
    text = MODEL + (
        '[server]\nlisten = "100.64.1.2"\nport = 9000\ndaily_spend_limit_usd = 2.5\n'
        "max_running_tasks = 4\napproval_timeout_secs = 60\n"
    )
    server = parse_config(text).server
    assert (server.listen, server.port) == ("100.64.1.2", 9000)
    assert server.daily_spend_limit_usd == Decimal("2.5")
    assert (server.max_running_tasks, server.approval_timeout_secs) == (4, 60)


@pytest.mark.parametrize(
    "line",
    [
        "port = 1023",
        "port = 65536",
        'port = "8765"',
        "daily_spend_limit_usd = -0.01",
        "daily_spend_limit_usd = inf",
        "max_running_tasks = 0",
        "max_running_tasks = 17",
        "approval_timeout_secs = 0",
        "approval_timeout_secs = 86401",
    ],
)
def test_srv_24_server_numbers_outside_their_range_are_refused(line: str) -> None:
    with pytest.raises(ConfigError, match=r"server\."):
        parse_config(MODEL + f"[server]\n{line}\n")


def test_srv_24_the_range_edges_are_allowed() -> None:
    text = MODEL + (
        "[server]\nport = 1024\ndaily_spend_limit_usd = 0\nmax_running_tasks = 16\n"
        "approval_timeout_secs = 86400\n"
    )
    server = parse_config(text).server
    assert (server.port, server.daily_spend_limit_usd) == (1024, 0)
    assert (server.max_running_tasks, server.approval_timeout_secs) == (16, 86400)
    assert parse_config(MODEL + "[server]\nport = 65535\nmax_running_tasks = 1\n").server.port == (
        65535
    )


ALLOWED_NETWORKS = [
    IPv4Network(n)
    for n in ("127.0.0.0/8", "100.64.0.0/10", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
] + [IPv6Network("::1/128"), IPv6Network("fc00::/7")]


def can_listen_on(address: str) -> bool:
    try:
        parse_config(MODEL + f'[server]\nlisten = "{address}"\n')
    except ConfigError:
        return False
    return True


@given(st.ip_addresses(v=4) | st.ip_addresses(v=6))
def test_srv_24_only_loopback_tailscale_and_private_addresses_may_be_listened_on(
    address: object,
) -> None:
    ip = ip_address(str(address))
    expected = any(ip.version == n.version and ip in n for n in ALLOWED_NETWORKS)
    assert can_listen_on(str(ip)) is expected


@given(st.sampled_from(ALLOWED_NETWORKS).flatmap(lambda n: st.ip_addresses(network=n)))
def test_srv_24_addresses_inside_the_allowed_ranges_are_accepted(address: object) -> None:
    assert can_listen_on(str(address))


@pytest.mark.parametrize(
    "address",
    [
        "0.0.0.0",
        "::",
        "8.8.8.8",
        "100.128.0.1",
        "172.32.0.1",
        "169.254.1.1",
        "fe80::1",
        "::ffff:8.8.8.8",
        "localhost",
        "example.com",
        "",
        "10.0.0.1%eth0",
        " 10.0.0.1",
    ],
)
def test_srv_24_a_public_address_a_wildcard_or_a_hostname_is_refused(address: str) -> None:
    assert not can_listen_on(address)


def test_srv_24_the_refusal_says_why_and_does_not_echo_the_address() -> None:
    with pytest.raises(ConfigError, match=r"server\.listen: .*private") as caught:
        parse_config(MODEL + '[server]\nlisten = "203.0.113.77"\n')
    assert "203.0.113.77" not in str(caught.value)


# CHAT 11: the [skills] table


def test_chat_11_skills_settings_have_defaults_and_accept_both_ends_of_their_ranges() -> None:
    skills = parse_config(MODEL).skills
    assert (skills.folders, skills.only) == ((), ())
    assert (skills.catalogue_chars, skills.description_chars, skills.warn_above) == (4000, 250, 10)
    text = (
        MODEL
        + '[skills]\nfolders = ["/srv/skills"]\nonly = ["report", "a-1"]\n'
        + "catalogue_chars = 500\ndescription_chars = 50\nwarn_above = 1\n"
    )
    low = parse_config(text).skills
    assert low.folders == ("/srv/skills",)
    assert low.only == ("report", "a-1")
    assert (low.catalogue_chars, low.description_chars, low.warn_above) == (500, 50, 1)
    text = MODEL + "[skills]\ncatalogue_chars = 20000\ndescription_chars = 1024\nwarn_above = 100\n"
    high = parse_config(text).skills
    assert (high.catalogue_chars, high.description_chars, high.warn_above) == (20000, 1024, 100)


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("catalogue_chars = 499", "catalogue_chars"),
        ("catalogue_chars = 20001", "catalogue_chars"),
        ('catalogue_chars = "4000"', "catalogue_chars"),
        ("description_chars = 49", "description_chars"),
        ("description_chars = 1025", "description_chars"),
        ("description_chars = 250.5", "description_chars"),
        ("warn_above = 0", "warn_above"),
        ("warn_above = 101", "warn_above"),
        ("warn_above = true", "warn_above"),
        ('folders = ["relative/path"]', "folders"),
        ('folders = ["~/skills"]', "folders"),
        ('folders = [""]', "folders"),
        ('folders = ["/a\\u0000b"]', "folders"),
        ('folders = "/a"', "folders"),
        ('only = ["Report"]', "only"),
        ('only = ["-a"]', "only"),
        ('only = ["a--b"]', "only"),
        ('only = ["a"] \nonly2 = 1', "only2"),
        ('only = ["' + "a" * 65 + '"]', "only"),
        ("only = [1]", "only"),
        ("colour = 1", "colour"),
    ],
)
def test_chat_11_a_bad_skills_setting_is_a_config_error_naming_the_key(line: str, key: str) -> None:
    with pytest.raises(ConfigError, match=rf"skills\.{key}"):
        parse_config(MODEL + f"[skills]\n{line}\n")


# SCHED 22: [orders]


def test_sched_22_orders_settings_default_to_the_users_answers() -> None:
    orders = parse_config(MODEL).orders
    assert orders.enabled is True
    assert orders.catch_up_minutes == 60
    assert orders.min_interval_minutes == 15
    assert orders.max_parallel == 2
    assert orders.daily_token_budget == 500_000
    assert orders.approval_wait_minutes == 60


def test_sched_22_orders_settings_can_be_set_and_the_range_edges_are_allowed() -> None:
    low = parse_config(
        MODEL + "[orders]\nenabled = false\ncatch_up_minutes = 0\nmin_interval_minutes = 15\n"
        "max_parallel = 1\ndaily_token_budget = 1\napproval_wait_minutes = 1\n"
    ).orders
    assert low.enabled is False
    assert (low.catch_up_minutes, low.max_parallel, low.daily_token_budget) == (0, 1, 1)
    high = parse_config(
        MODEL + "[orders]\ncatch_up_minutes = 1440\nmin_interval_minutes = 60\nmax_parallel = 4\n"
        "daily_token_budget = 10000000\napproval_wait_minutes = 1440\n"
    ).orders
    assert (high.catch_up_minutes, high.min_interval_minutes) == (1440, 60)
    assert (high.max_parallel, high.daily_token_budget, high.approval_wait_minutes) == (
        4,
        10_000_000,
        1440,
    )


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("catch_up_minutes = -1", "catch_up_minutes"),
        ("catch_up_minutes = 1441", "catch_up_minutes"),
        ("min_interval_minutes = 14", "min_interval_minutes"),
        ("max_parallel = 0", "max_parallel"),
        ("max_parallel = 5", "max_parallel"),
        ("daily_token_budget = 0", "daily_token_budget"),
        ("daily_token_budget = 10000001", "daily_token_budget"),
        ("approval_wait_minutes = 0", "approval_wait_minutes"),
        ("approval_wait_minutes = 1441", "approval_wait_minutes"),
        ('enabled = "yes"', "enabled"),
        ("max_parallell = 2", "max_parallell"),
    ],
)
def test_sched_22_a_bad_orders_value_or_key_is_a_config_error_naming_the_key(
    line: str, key: str
) -> None:
    with pytest.raises(ConfigError, match=rf"^orders\.{key}:"):
        parse_config(MODEL + f"[orders]\n{line}\n")


def test_set_5_there_is_no_dollar_limit_unless_the_user_sets_one() -> None:
    assert parse_config(MODEL).server.daily_spend_limit_usd is None
    server = parse_config(MODEL + "[server]\ndaily_spend_limit_usd = 0.5\n").server
    assert server.daily_spend_limit_usd == Decimal("0.5")


def test_set_4_the_token_budget_defaults_to_half_a_million() -> None:
    assert parse_config(MODEL).server.daily_token_budget == 500_000


@pytest.mark.parametrize("value", [1000, 100_000_000])
def test_set_4_token_budget_bounds_are_accepted(value: int) -> None:
    server = parse_config(MODEL + f"[server]\ndaily_token_budget = {value}\n").server
    assert server.daily_token_budget == value


@pytest.mark.parametrize("value", ["999", "100000001", "0", "-5", "1000.0", '"1000"', "true"])
def test_set_4_token_budget_outside_the_bounds_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match=r"^server\.daily_token_budget:"):
        parse_config(MODEL + f"[server]\ndaily_token_budget = {value}\n")


def test_set_4_the_chat_starts_the_server_by_default_and_the_flag_is_strict() -> None:
    assert parse_config(MODEL).server.start_with_chat is True
    assert (
        parse_config(MODEL + "[server]\nstart_with_chat = false\n").server.start_with_chat is False
    )
    with pytest.raises(ConfigError, match=r"^server\.start_with_chat:"):
        parse_config(MODEL + '[server]\nstart_with_chat = "yes"\n')


def test_set_8_a_file_without_a_version_is_version_one() -> None:
    assert parse_config(MODEL).config_version == 1
    assert parse_config("config_version = 1\n" + MODEL).config_version == 1


def test_set_8_a_newer_version_is_refused() -> None:
    with pytest.raises(ConfigError, match="written by a newer AgentOS") as caught:
        parse_config("config_version = 2\n" + MODEL)
    assert str(caught.value).startswith("config_version:")


@pytest.mark.parametrize("value", ["0", "-1", "1.0", '"1"', "true"])
def test_set_8_a_bad_version_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match=r"^config_version:"):
        parse_config(f"config_version = {value}\n" + MODEL)


# PRX 4: the public address


def public_url_problem(url: str) -> bool:
    try:
        parse_config(MODEL + f'[server]\npublic_url = "{url}"\n')
    except ConfigError:
        return True
    return False


def test_prx_5_there_is_no_public_address_by_default() -> None:
    assert parse_config(MODEL).server.public_url == ""


def test_prx_4_a_plain_https_host_name_is_accepted() -> None:
    assert not public_url_problem("https://access.sakha.dev")
    assert not public_url_problem("https://a-b.example.co.uk")


@pytest.mark.parametrize(
    "url",
    [
        "http://access.sakha.dev",
        "access.sakha.dev",
        "https://",
        "https://access.sakha.dev/",
        "https://access.sakha.dev/app",
        "https://access.sakha.dev:8443",
        "https://user@access.sakha.dev",
        "https://user:pw@access.sakha.dev",
        "https://*.sakha.dev",
        "https://203.0.113.5",
        "https://[2001:db8::1]",
        "https://Access.Sakha.dev",
        "https://access.sakha.dev ",
        "https:// access.sakha.dev",
        "https://access.sakha.dev\\n",
        "https://access.sakha.dev\\t",
        "https://access.sakha.dev?x=1",
        "https://access.sakha.dev#x",
        "https://localhost",
        "https://-bad.sakha.dev",
        "https://bad..sakha.dev",
    ],
)
def test_prx_4_an_address_that_is_not_a_plain_https_host_name_is_refused(url: str) -> None:
    assert public_url_problem(url)
