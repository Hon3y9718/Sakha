"""Settings from `config.toml`. This module only parses text; the CLI reads the file."""

from __future__ import annotations

import posixpath
import tomllib
from decimal import Decimal
from ipaddress import IPv4Network, IPv6Network, ip_address
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails

from agentos.core.connectors import ConnectorError, check_connector_name, check_launcher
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

MAX_RUNNING_TASKS_LIMIT = 16
MAX_APPROVAL_TIMEOUT_SECS = 86400

# The only addresses the server may listen on: this machine, Tailscale and private networks.
_LISTEN_NETWORKS = (
    IPv4Network("127.0.0.0/8"),
    IPv4Network("100.64.0.0/10"),
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
    IPv6Network("::1/128"),
    IPv6Network("fc00::/7"),
)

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


class Price(BaseModel):
    """What a model costs, in dollars per million input and per million output tokens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
    output: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class ServerConfig(BaseModel):
    """The headless server: where it listens, how much it may spend, how much it runs at once."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    listen: str = "127.0.0.1"
    port: Annotated[int, Field(ge=1024, le=65535, strict=True)] = 8765
    daily_spend_limit_usd: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)] = Decimal("1.00")
    max_running_tasks: Annotated[int, Field(ge=1, le=MAX_RUNNING_TASKS_LIMIT, strict=True)] = 2
    approval_timeout_secs: Annotated[
        int, Field(ge=1, le=MAX_APPROVAL_TIMEOUT_SECS, strict=True)
    ] = 900

    @field_validator("listen")
    @classmethod
    def _private_address_only(cls, value: str) -> str:
        try:
            address = ip_address(value)
            allowed = "%" not in value and any(
                address.version == n.version and address in n for n in _LISTEN_NETWORKS
            )
        except ValueError:
            allowed = False
        if not allowed:
            raise ValueError(
                "must be a loopback, Tailscale (100.64.0.0/10) or private network address; "
                "a public address, 0.0.0.0, :: or a hostname is refused because the API "
                "must never be reachable from the internet"
            )
        return value


class OrdersConfig(BaseModel):
    """Standing orders: whether they run, how late a run may start, and what they may use."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: Annotated[bool, Field(strict=True)] = True
    catch_up_minutes: Annotated[int, Field(ge=0, le=1440, strict=True)] = 60
    min_interval_minutes: Annotated[int, Field(ge=15, strict=True)] = 15
    max_parallel: Annotated[int, Field(ge=1, le=4, strict=True)] = 2
    daily_token_budget: Annotated[int, Field(ge=1, le=10_000_000, strict=True)] = 500_000
    approval_wait_minutes: Annotated[int, Field(ge=1, le=1440, strict=True)] = 60


MAX_CONNECTOR_TIMEOUT_SECS = 600
# A header name as HTTP allows it.
HeaderName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,64}$")]
ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
HostName = Annotated[
    str,
    StringConstraints(pattern=r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?$"),
]
FolderText = Annotated[str, StringConstraints(min_length=1, pattern=r"^[^\x00-\x1f\x7f]+$")]


class McpServerConfig(BaseModel):
    """One outside tool server: what runs or where it is, and everything it may use."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    command: (
        tuple[Annotated[str, StringConstraints(min_length=1, pattern=r"^[^\x00]+$")], ...] | None
    ) = None
    url: str | None = None
    enabled: Annotated[bool, Field(strict=True)] = False
    hosts: tuple[HostName, ...] = ()
    read: tuple[FolderText, ...] = ()
    write: tuple[FolderText, ...] = ()
    # Secret name to the environment variable (command) or HTTP header (url) it goes into.
    secrets: dict[EnvVarName, str] = {}
    timeout_secs: Annotated[int, Field(ge=1, le=MAX_CONNECTOR_TIMEOUT_SECS, strict=True)] = 60
    trusted_tools: tuple[ToolName, ...] = ()
    elicitation: Literal["refuse", "allow"] = "refuse"

    @field_validator("command")
    @classmethod
    def _pinned_launcher(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is not None:
            if not value:
                raise ValueError("must list the program and its arguments")
            try:
                check_launcher(value)
            except ConnectorError as error:
                raise ValueError(str(error)) from None
        return value

    @field_validator("url")
    @classmethod
    def _https_only(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            not value.isprintable()
            or " " in value
            or parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.fragment
            or "#" in value
        ):
            raise ValueError("must be an https:// address with a host, no user name and no #")
        return value

    @model_validator(mode="after")
    def _one_way_to_reach_it(self) -> McpServerConfig:
        if (self.command is None) == (self.url is None):
            raise ValueError("needs exactly one of command or url")
        target = EnvVarName if self.command is not None else HeaderName
        for name in self.secrets.values():
            try:
                TypeAdapter(target).validate_python(name)
            except ValidationError:
                kind = "an environment variable name" if self.command else "an HTTP header name"
                raise ValueError(f"secrets must go into {kind}") from None
        return self


class ConnectorsConfig(BaseModel):
    """Outside tool sources. None are configured by default."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mcp: dict[str, McpServerConfig] = {}

    @field_validator("mcp")
    @classmethod
    def _names(cls, value: dict[str, McpServerConfig]) -> dict[str, McpServerConfig]:
        for name in value:
            try:
                check_connector_name(name)
            except ConnectorError as error:
                raise ValueError(str(error)) from None
        return value


def _inside(folder: str, roots: tuple[str, ...]) -> bool:
    path = posixpath.normpath(folder)
    return any(
        path == r or path.startswith(r.rstrip("/") + "/") for r in map(posixpath.normpath, roots)
    )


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


class GrantsConfig(BaseModel):
    """The `[grants]` block AgentOS writes itself; each entry is checked when the grants load."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    folder: tuple[object, ...] = ()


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
    grants: GrantsConfig = GrantsConfig()
    server: ServerConfig = ServerConfig()
    orders: OrdersConfig = OrdersConfig()
    connectors: ConnectorsConfig = ConnectorsConfig()
    prices: dict[ModelSpec, Price] = {}

    @model_validator(mode="after")
    def _connector_folders_are_allowed(self) -> Config:
        outside: list[InitErrorDetails] = []
        for name, one in self.connectors.mcp.items():
            for key in ("read", "write"):
                if not all(_inside(f, self.files.allowed) for f in getattr(one, key)):
                    outside.append(
                        InitErrorDetails(
                            type="value_error",
                            loc=("connectors", "mcp", name, key),
                            input=getattr(one, key),
                            ctx={"error": "every folder must be inside [files] allowed"},
                        )
                    )
        if outside:
            raise ValidationError.from_exception_data("Config", outside)
        return self

    @field_validator("prices", mode="before")
    @classmethod
    def _parse_prices(cls, value: object) -> dict[ModelSpec, object]:
        if not isinstance(value, dict):
            raise ValueError("must be a table of provider:model entries")
        parsed: dict[ModelSpec, object] = {}
        for key, price in value.items():  # pyright: ignore[reportUnknownVariableType]
            try:
                parsed[ModelSpec.parse(str(key))] = Price.model_validate(price)  # pyright: ignore[reportUnknownArgumentType]
            except ModelSpecError, ValidationError:
                raise ValueError(
                    "each key must look like provider:model and each value like "
                    "{ input = 0.4, output = 1.6 } (dollars per million tokens, not negative)"
                ) from None
        return parsed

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
