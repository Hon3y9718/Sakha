"""Settings from `config.toml`. This module only parses text; the CLI reads the file."""

from __future__ import annotations

import tomllib
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from agentos.core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    MAX_OUTPUT_TOKENS_LIMIT,
    ModelSpec,
    ModelSpecError,
    Provider,
)
from agentos.core.shellrisk import MAX_RULE_CHARS, RULE_PATTERN

MAX_STEPS_LIMIT = 100
DEFAULT_MAX_STEPS = 20
MAX_READ_BYTES_LIMIT = 4 * 1024 * 1024
DEFAULT_MAX_READ_BYTES = 256 * 1024
MAX_SHELL_TIMEOUT_SECS = 3600
MAX_DOMAIN_APPROVAL_SECS = 600
MAX_OUTPUT_CAP_BYTES = 1024 * 1024
DEFAULT_SHELL_PATH = "~/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

EnvVarName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*$")]

# Strings starting like this are API keys, which never belong in a config file.
_KEY_PREFIXES = ("sk-", "gsk_", "AIza")


class ConfigError(ValueError):
    """The config text is not valid. Messages name the key and never contain a value."""


class PolicyConfig(BaseModel):
    """Tools the user wants to ask about (`always_risky`) or trust (`trusted_external`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    always_risky: tuple[str, ...] = ()
    trusted_external: tuple[str, ...] = ()


class FilesConfig(BaseModel):
    """The folders the file tools may use (none by default) and the most one read returns."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: tuple[Annotated[str, StringConstraints(min_length=1, pattern=r"^[^\x00]+$")], ...] = ()
    max_read_bytes: Annotated[int, Field(ge=1, le=MAX_READ_BYTES_LIMIT, strict=True)] = (
        DEFAULT_MAX_READ_BYTES
    )


# A host, `*.host` or `host:port`, as srt takes them.
DomainPattern = Annotated[
    str,
    StringConstraints(pattern=r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?$"),
]
PathText = Annotated[str, StringConstraints(min_length=1, pattern=r"^[^\x00]+$")]
# A saved shell rule: one to three plain words, as in `pytest` or `git add`.
ShellRule = Annotated[
    str, StringConstraints(max_length=MAX_RULE_CHARS, pattern=f"^{RULE_PATTERN}$")
]


class ShellConfig(BaseModel):
    """How shell commands run: limits, the domains they may reach, and where they find tools."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: Annotated[bool, Field(strict=True)] = True
    timeout_secs: Annotated[int, Field(ge=1, le=MAX_SHELL_TIMEOUT_SECS, strict=True)] = 60
    domain_approval_timeout_secs: Annotated[
        int, Field(ge=1, le=MAX_DOMAIN_APPROVAL_SECS, strict=True)
    ] = 120
    output_cap_bytes: Annotated[int, Field(ge=1, le=MAX_OUTPUT_CAP_BYTES, strict=True)] = 16384
    allowed_domains: tuple[DomainPattern, ...] = ()
    path: PathText = DEFAULT_SHELL_PATH
    read_only: tuple[PathText, ...] = ("~/.cargo/bin", "~/.rustup")
    trusted: tuple[ShellRule, ...] = ()


# Agent Skills names: lowercase letters and digits joined by single hyphens, at most 64.
SKILL_NAME_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
MAX_SKILL_NAME = 64
SkillName = Annotated[str, StringConstraints(max_length=MAX_SKILL_NAME, pattern=SKILL_NAME_PATTERN)]


class SkillsConfig(BaseModel):
    """Where skills are found, which are offered, and how much of the catalogue they may fill."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    folders: tuple[Annotated[str, StringConstraints(pattern=r"^/[^\x00]*$")], ...] = ()
    only: tuple[SkillName, ...] = ()
    catalogue_chars: Annotated[int, Field(ge=500, le=20000, strict=True)] = 4000
    description_chars: Annotated[int, Field(ge=50, le=1024, strict=True)] = 250
    warn_above: Annotated[int, Field(ge=1, le=100, strict=True)] = 10


class VoiceConfig(BaseModel):
    """Speaking to AgentOS: off unless `enabled`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: Annotated[bool, Field(strict=True)] = False
    mode: Literal["push_to_talk", "wake_word"] = "push_to_talk"
    max_utterance_secs: Annotated[int, Field(ge=1, le=120, strict=True)] = 30
    silence_stop_secs: Annotated[float, Field(ge=0.5, le=10, strict=True)] = 2
    wake_sensitivity: Annotated[float, Field(ge=0.1, le=0.9, strict=True)] = 0.5
    sound_cues: Annotated[bool, Field(strict=True)] = True


def default_secret_name(provider: Provider) -> str:
    """The name a provider's API key is looked up under when `[secrets]` does not give one."""
    return f"{provider.value.upper()}_API_KEY"


class Config(BaseModel):
    """AgentOS settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: Literal["production", "development"] = "production"
    model: ModelSpec
    max_steps: Annotated[int, Field(ge=1, le=MAX_STEPS_LIMIT, strict=True)] = DEFAULT_MAX_STEPS
    # The longest reply one model call may give; a larger value can cost more per call.
    max_output_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS_LIMIT, strict=True)] = (
        DEFAULT_MAX_OUTPUT_TOKENS
    )
    secrets: dict[Provider, EnvVarName] = {}
    policy: PolicyConfig = PolicyConfig()
    files: FilesConfig = FilesConfig()
    shell: ShellConfig = ShellConfig()
    skills: SkillsConfig = SkillsConfig()
    voice: VoiceConfig = VoiceConfig()

    @field_validator("model", mode="before")
    @classmethod
    def _parse_model(cls, value: object) -> ModelSpec:
        if not isinstance(value, str):
            raise ValueError("must be a string like provider:model")
        try:
            return ModelSpec.parse(value)
        except ModelSpecError:
            raise ValueError(
                "must look like provider:model, for example anthropic:claude-sonnet-5-5"
            ) from None


def parse_config(text: str) -> Config:
    """Parses and validates the text of `config.toml`; raises `ConfigError` if it is invalid."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"config is not valid TOML: {error}") from None
    if (path := _key_like_path(data, "")) is not None:
        raise ConfigError(
            f"{path}: looks like an API key; put its environment variable name in [secrets]"
        )
    try:
        return Config.model_validate(data)
    except ValidationError as error:
        lines = (f"{_dotted(p['loc'])}: {p['msg']}" for p in error.errors())
        raise ConfigError("; ".join(lines)) from None


def _dotted(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location if part != "[key]")


def _key_like_path(value: object, path: str) -> str | None:
    """The dotted path of the first string that starts like an API key, if any."""
    if isinstance(value, str):
        return path if value.startswith(_KEY_PREFIXES) else None
    children: list[tuple[str, object]] = []
    if isinstance(value, dict):
        children = [(f"{path}.{k}".lstrip("."), v) for k, v in value.items()]  # pyright: ignore[reportUnknownVariableType]
    elif isinstance(value, list):
        children = [(path, v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return next((found for c in children if (found := _key_like_path(c[1], c[0]))), None)
