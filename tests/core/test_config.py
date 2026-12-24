"""Acceptance tests for config parsing (docs/PLAN.md, CFG 1, 2, 5-10)."""

import contextlib
import re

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


# VOICE 1, 2


def test_voice_1_no_voice_table_means_voice_off_with_push_to_talk_defaults() -> None:
    voice = parse_config(MODEL).voice
    assert voice.enabled is False
    assert voice.mode == "push_to_talk"
    assert (voice.max_utterance_secs, voice.silence_stop_secs) == (30, 2)
    assert voice.wake_sensitivity == 0.5
    assert voice.sound_cues is True


def test_voice_2_voice_table_is_read_and_accepts_both_ends_of_each_range() -> None:
    low = parse_config(
        MODEL
        + "[voice]\nenabled = true\nmode = 'wake_word'\nmax_utterance_secs = 1\n"
        + "silence_stop_secs = 0.5\nwake_sensitivity = 0.1\nsound_cues = false\n"
    ).voice
    assert (low.enabled, low.mode, low.sound_cues) == (True, "wake_word", False)
    assert (low.max_utterance_secs, low.silence_stop_secs, low.wake_sensitivity) == (1, 0.5, 0.1)
    high = parse_config(
        MODEL
        + "[voice]\nmax_utterance_secs = 120\nsilence_stop_secs = 10\nwake_sensitivity = 0.9\n"
    ).voice
    assert (high.max_utterance_secs, high.silence_stop_secs, high.wake_sensitivity) == (
        120,
        10,
        0.9,
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", '"yes"'),
        ("enabled", "1"),
        ("mode", '"always"'),
        ("mode", "1"),
        ("max_utterance_secs", "0"),
        ("max_utterance_secs", "121"),
        ("max_utterance_secs", '"30"'),
        ("silence_stop_secs", "0.4"),
        ("silence_stop_secs", "10.1"),
        ("silence_stop_secs", "true"),
        ("wake_sensitivity", "0.05"),
        ("wake_sensitivity", "0.95"),
        ("wake_sensitivity", '"0.5"'),
        ("sound_cues", '"no"'),
        ("volume", "3"),
    ],
)
def test_voice_2_any_other_key_or_value_is_refused_and_the_key_named(key: str, value: str) -> None:
    with pytest.raises(ConfigError, match=f"voice.{key}"):
        parse_config(MODEL + f"[voice]\n{key} = {value}\n")
