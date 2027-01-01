"""The one list of settings: what each is, who may change it, and how a typed value is read.

The CLI, the server API, the web and the chat tools all take their rules from here.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from types import NoneType, UnionType
from typing import Annotated, Literal, Union, cast, get_args, get_origin

from pydantic import BaseModel, ValidationError

from agentos.core.config import CONFIG_VERSION, Config, show_value
from agentos.core.models import DEFAULT_MODEL, SUGGESTED_MODELS, ModelSpec, Provider

Tier = Literal["plain", "secret", "widens"]


class SettingError(ValueError):
    """A setting name or value that is not acceptable. Messages never contain the value."""


@dataclass(frozen=True, slots=True)
class SettingEntry:
    """One setting: its dotted name, who may change it, and when a change takes effect."""

    name: str
    tier: Tier
    description: str
    applies_now: bool  # False: the server needs a restart
    console_only: bool  # only the file or `config set` on the console may change it
    read_only: bool  # not set by typing a value (keys, tables, the version)

    @property
    def key(self) -> str:
        """The last part of the name, as written in the file."""
        return self.name.rpartition(".")[2]


_DESCRIPTIONS = (
    ("config_version", "Version of this file's layout; AgentOS refuses a newer one."),
    ("mode", "Run mode: production or development."),
    ("model", "The model every task uses, as provider:name."),
    ("max_steps", "Most model turns one task may take before it stops."),
    ("max_output_tokens", "Longest reply one model call may give."),
    ("secrets", "Environment variable names that hold API keys (never the keys)."),
    ("policy.always_risky", "Tools that always ask before running."),
    ("policy.trusted_external", "Outside tools that run without asking."),
    ("files.allowed", "Folders the file tools may use."),
    ("files.max_read_bytes", "Most bytes one file read returns."),
    ("shell.enabled", "Whether the shell tool is on."),
    ("shell.timeout_secs", "Seconds a shell command may run."),
    ("shell.domain_approval_timeout_secs", "Seconds to wait for a new domain to be approved."),
    ("shell.output_cap_bytes", "Most output bytes kept from one shell command."),
    ("shell.allowed_domains", "Domains shell commands may reach."),
    ("shell.path", "Folders searched for programs inside the shell sandbox."),
    ("shell.read_only", "Folders the shell may read but not change."),
    ("shell.trusted", "Shell commands that run without asking."),
    ("skills.folders", "Folders searched for skills."),
    ("skills.only", "Skill names to offer; empty offers all."),
    ("skills.catalogue_chars", "Most characters of the skill list shown to the model."),
    ("skills.description_chars", "Most characters of one skill description in that list."),
    ("skills.warn_above", "Warn when more skills than this are offered."),
    ("grants", "Folder grants AgentOS records when you allow them."),
    ("access.workspace_created", "Set by AgentOS once the workspace folder has been made."),
    ("access.default_reads", "Whether the first start grants read on Desktop, Documents and more."),
    ("access.defaults_applied", "Set by AgentOS once the default read folders were granted."),
    ("access.scope", "How far `agentos serve` may reach: home, workspace or a list of folders."),
    ("server.listen", "Address the server listens on (this machine or a private network)."),
    ("server.public_url", "The https address people reach this server at through a proxy."),
    ("server.port", "Port the server listens on."),
    ("server.daily_token_budget", "Most tokens the server's tasks use per day; needs no prices."),
    ("server.daily_spend_limit_usd", "Optional daily dollar limit; needs prices for the model."),
    ("server.start_with_chat", "Whether starting the chat also starts the background server."),
    ("server.max_running_tasks", "Most tasks the server runs at once."),
    ("server.max_tasks_per_client", "Most tasks one connected program may run at once."),
    ("server.approval_timeout_secs", "Seconds the server waits for an approval."),
    ("orders.enabled", "Whether standing orders run."),
    ("orders.catch_up_minutes", "How late a missed order run may still start."),
    ("orders.min_interval_minutes", "Shortest time between two runs of one order."),
    ("orders.max_parallel", "Most order runs at once."),
    ("orders.daily_token_budget", "Most tokens standing orders use per day."),
    ("orders.approval_wait_minutes", "Minutes an order waits for an approval."),
    ("mcp.server", "The AgentOS server that `agentos mcp` talks to."),
    ("connectors", "Outside tool sources (MCP servers)."),
    ("prices", "Model prices in dollars per million tokens, only for a dollar limit."),
)
_WIDENS = frozenset(
    {
        "files.allowed", "shell.trusted", "shell.allowed_domains", "shell.read_only",
        "shell.path", "shell.enabled", "policy.always_risky", "policy.trusted_external",
        "connectors", "grants", "orders.enabled", "skills.folders",
    }
)  # fmt: skip
_APPLIES_NOW = frozenset(
    {
        "model", "max_steps", "max_output_tokens", "server.daily_token_budget",
        "server.daily_spend_limit_usd", "prices", "server.approval_timeout_secs",
        "orders.catch_up_minutes", "orders.min_interval_minutes", "orders.max_parallel",
        "orders.daily_token_budget", "orders.approval_wait_minutes",
    }
)  # fmt: skip
_CONSOLE_ONLY = frozenset({"server.listen", "server.public_url", "mode", "mcp.server"})
_READ_ONLY = frozenset(
    {
        "config_version", "secrets", "grants", "access.workspace_created",
        "access.default_reads", "access.defaults_applied", "access.scope", "connectors", "prices",
    }
)  # fmt: skip


def _tier(name: str) -> Tier:
    if name == "secrets":
        return "secret"
    return "widens" if name in _WIDENS else "plain"


REGISTRY: tuple[SettingEntry, ...] = tuple(
    SettingEntry(
        name, _tier(name), text, name in _APPLIES_NOW, name in _CONSOLE_ONLY, name in _READ_ONLY
    )
    for name, text in _DESCRIPTIONS
)
_BY_NAME = {e.name: e for e in REGISTRY}
_DEFAULTS = Config.model_validate({"model": str(DEFAULT_MODEL)})

_KIND_WORDS = {
    "int": "a whole number",
    "bool": "true or false",
    "decimal": "a number like 2.5",
}


def entry(name: str) -> SettingEntry:
    """The registry entry called `name`; raises `SettingError` for an unknown name."""
    if (found := _BY_NAME.get(name)) is None:
        raise SettingError(f"no setting called {name!r}")
    return found


def default_model(provider: Provider) -> ModelSpec:
    """The model a provider starts with: the first of its suggested names."""
    return ModelSpec(provider, SUGGESTED_MODELS[provider][0])


def _field_type(name: str) -> object:
    model: type[BaseModel] = Config
    *parents, last = name.split(".")
    for part in parents:
        sub = model.model_fields[part].annotation
        assert isinstance(sub, type)
        assert issubclass(sub, BaseModel)
        model = sub
    return model.model_fields[last].annotation


def _kind(name: str) -> Literal["int", "bool", "decimal", "list", "text"]:
    annotation = _field_type(name)
    if get_origin(annotation) in (UnionType, Union):
        annotation = next(a for a in get_args(annotation) if a is not NoneType)
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "int"
    if annotation is Decimal:
        return "decimal"
    return "list" if get_origin(annotation) is tuple else "text"


def settable_names() -> tuple[str, ...]:
    """What `config set`, the API, the web and the chat tool may change: plain settings only."""
    return tuple(
        e.name for e in REGISTRY if e.tier == "plain" and not e.console_only and not e.read_only
    )


def _typed(name: str, text: str) -> object:
    kind = _kind(name)
    if kind == "text":
        return text
    if kind == "list":
        return [part.strip() for part in text.split(",") if part.strip()]
    try:
        data = tomllib.loads(f"v = {text}", parse_float=Decimal)
    except tomllib.TOMLDecodeError:
        data = {}
    value = data.get("v")
    numeric = isinstance(value, (int, Decimal)) and not isinstance(value, bool)
    right = {
        "bool": isinstance(value, bool),
        "int": isinstance(value, int) and numeric,
        "decimal": numeric,
    }[kind]
    if len(data) != 1 or not right:
        raise SettingError(f"{name} must be {_KIND_WORDS[kind]}")
    return value


def parse_value(name: str, text: str) -> object:
    """The value of `name` for the text a user typed; raises `SettingError` if it is not valid.

    Whether the setting may be changed through a channel is `settable_names`; this only reads.
    """
    if entry(name).read_only:
        raise SettingError(f"{name} cannot be changed this way")
    nested = _typed(name, text)
    for part in reversed(name.split(".")):
        nested = {part: nested}
    data: dict[str, object] = {"model": str(DEFAULT_MODEL), **cast("dict[str, object]", nested)}
    try:
        config = Config.model_validate(data)
    except ValidationError as error:
        message = error.errors()[0]["msg"].removeprefix("Value error, ")
        raise SettingError(f"{name}: {message}") from None
    return _lookup(config, name)


def differences(config: Config) -> list[tuple[str, str, str]]:
    """Each typed setting that is not at its default: name, value shown, default shown."""
    found: list[tuple[str, str, str]] = []
    for e in REGISTRY:
        if e.read_only:
            continue
        value, default = _lookup(config, e.name), _lookup(_DEFAULTS, e.name)
        if e.name == "model":
            assert isinstance(value, ModelSpec)
            default = default_model(value.provider)
        if value != default:
            found.append((e.name, show_value(value), show_value(default)))
    return found


def _lookup(config: Config, name: str) -> object:
    value: object = config
    for part in name.split("."):
        value = getattr(value, part)
    return value


_EXAMPLES = {"server.daily_spend_limit_usd": "1.00"}

# Lists that start empty (or fixed), by table: written as real keys so they can be filled in.
_LISTS = {
    "files": [("allowed", "Folders the agent is allowed to use.", "[]")],
    "shell": [
        ("trusted", "Shell commands that run without asking.", "[]"),
        ("allowed_domains", "Web addresses shell commands may reach.", "[]"),
        ("read_only", "Folders shell commands may read but not change.", None),
    ],
    "skills": [("folders", "Extra folders to look for skills in.", "[]")],
}


def default_config_text(provider: Provider) -> str:
    """The complete commented `config.toml` written at first use for `provider`.

    Every plain setting is at its default. Allowed folders, trusted shell rules, allowed
    domains, connectors, grants, secrets and prices are present and empty: there are no keys
    and no prices.
    """
    out = [
        "# AgentOS settings. Edit a value and save; `agentos config diff` lists your changes.",
        f"config_version = {CONFIG_VERSION}",
    ]
    table = ""

    def lists(name: str) -> list[str]:
        shown = [
            (
                key,
                text,
                show_value(getattr(getattr(_DEFAULTS, name), key)) if value is None else value,
            )
            for key, text, value in _LISTS.get(name, [])
        ]
        return [line for key, text, value in shown for line in (f"# {text}", f"{key} = {value}")]

    for e in REGISTRY:
        if e.tier != "plain" or e.read_only:
            continue
        head = e.name.rpartition(".")[0]
        if head != table:
            out += lists(table)
            out += ["", f"[{head}]"]
            table = head
        value = default_model(provider) if e.name == "model" else _lookup(_DEFAULTS, e.name)
        shown = show_value(value) if value is not None else _EXAMPLES[e.name]
        out += [f"# {e.description}", f"{'' if value is not None else '# '}{e.key} = {shown}"]
    out += lists(table)
    out += [
        "",
        "# Extra rules. Always ask for these tools, and tools you trust to reach outside.",
        "[policy]",
        "always_risky = []",
        "trusted_external = []",
        "",
        "# Folders AgentOS has been allowed into. It fills this in when you say yes to a folder.",
        "[grants]",
        "",
        "# Outside tool servers. Add one with `agentos connectors add`.",
        "[connectors]",
        "[connectors.mcp]",
        "",
        "# Which environment variable holds each provider's key. Never put a key here.",
        "[secrets]",
        "",
        "# Prices are only needed with a dollar limit. Dollars per million tokens, from your",
        "# provider's price page. None are made up: add your own.",
        "[prices]",
        '# "provider:model" = { input = 0.00, output = 0.00 }',
        "",
    ]
    return "\n".join(out)
