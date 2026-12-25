"""Rules for outside tool servers (connectors): names, pinned launchers, caps, review, risk."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from agentos.core.escape import escape_for_display
from agentos.core.google import GoogleKind, google_kind
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.tools import Risk, Risky, Safe

MAX_TOOLS = 100
MAX_DESCRIPTION_BYTES = 2048
MAX_SCHEMA_BYTES = 16384

_CONNECTOR_NAME = re.compile(r"[a-z0-9-]{1,32}")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")

_NPM = re.compile(r"(@[A-Za-z0-9._~-]+/)?[A-Za-z0-9._~-]+@\d+\.\d+\.\d+([-+][0-9A-Za-z.+-]+)?")
_PYTHON = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==\d+(\.\d+)*[0-9A-Za-z.+_-]*"
)
_DIGEST = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}")

# program -> (subcommand that makes it a launcher, forms of an exact version)
_LAUNCHERS: dict[str, tuple[str | None, tuple[re.Pattern[str], ...]]] = {
    "npx": (None, (_NPM,)),
    "bunx": (None, (_NPM,)),
    "uvx": (None, (_PYTHON, _NPM)),
    "pipx": ("run", (_PYTHON,)),
    "pnpm": ("dlx", (_NPM,)),
    "yarn": ("dlx", (_NPM,)),
    "npm": ("exec", (_NPM,)),
    "docker": ("run", (_DIGEST,)),
    "podman": ("run", (_DIGEST,)),
}
_CONTAINERS = frozenset({"docker", "podman"})
_PACKAGE_OPTIONS = frozenset({"-p", "--package", "--from", "--with"})


class ConnectorError(Exception):
    """A connector name or command breaks the rules."""


def check_connector_name(name: str) -> None:
    """Raise unless `name` is 1 to 32 lowercase letters, digits or `-`, and not `google`."""
    if not _CONNECTOR_NAME.fullmatch(name) or name == "google":
        raise ConnectorError(
            f"{escape_for_display(name)!r} is not a valid connector name: use 1 to 32 lowercase "
            "letters, digits or '-', and not 'google'"
        )


def check_launcher(command: Sequence[str]) -> None:
    """Raise unless a package launcher in `command` names every package at an exact version."""
    if not command:
        return
    program = command[0].rsplit("/", 1)[-1]
    if program not in _LAUNCHERS:
        return
    subcommand, forms = _LAUNCHERS[program]
    args = list(command[1:])
    if subcommand is not None:
        if args[:1] != [subcommand]:
            return
        args = args[1:]

    def check(spec: str) -> None:
        if not any(form.fullmatch(spec) for form in forms):
            raise ConnectorError(
                f"{escape_for_display(spec)!r} must name an exact version (for {program})"
            )

    found = False
    skip = False
    for index, arg in enumerate(args):
        if skip:
            skip = False
        elif not arg.startswith("-"):
            if not found:
                check(arg)
            found = True
        elif program not in _CONTAINERS:
            option, equals, value = arg.partition("=")
            if option in _PACKAGE_OPTIONS:
                if equals:
                    check(value)
                elif index + 1 < len(args):
                    check(args[index + 1])
                    skip = True
    if not found:
        raise ConnectorError(f"{program} needs a package at an exact version")


@dataclass(frozen=True, slots=True)
class McpTool:
    """A tool as the server sent it."""

    name: str
    description: str
    input_schema: JsonValue
    annotations: JsonObject


@dataclass(frozen=True, slots=True)
class OfferedTool:
    """A server's tool that passed the checks, with text made safe to show."""

    name: str
    joined_name: str
    description: str
    input_schema: JsonObject
    annotations: JsonObject
    fingerprint: str


def _canonical(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def fingerprint(tool: McpTool) -> str:
    """SHA-256 of the tool as the server sent it, so any change to it shows."""
    whole: JsonObject = {
        "name": tool.name,
        "description": tool.description,
        "input_schema": tool.input_schema,
        "annotations": tool.annotations,
    }
    return hashlib.sha256(_canonical(whole).encode()).hexdigest()


def _escape_json(value: JsonValue) -> JsonValue:
    """`value` with every string (and key) escaped; layout is kept because JSON encodes it."""
    if isinstance(value, str):
        return escape_for_display(value, keep_layout=True)
    if isinstance(value, list):
        return [_escape_json(item) for item in value]
    if isinstance(value, dict):
        return _escape_object(value)
    return value


def _escape_object(value: JsonObject) -> JsonObject:
    return {escape_for_display(k, keep_layout=True): _escape_json(v) for k, v in value.items()}


def _cut(text: str, limit: int) -> str:
    return text.encode()[:limit].decode(errors="ignore")


def accept_tools(
    server: str,
    tools: Iterable[McpTool],
    taken: Collection[str],
    *,
    google_host: str | None = None,
) -> tuple[list[OfferedTool], list[str]]:
    """The tools that pass the name, count and schema rules, and a notice for each one skipped.

    On a Google server a tool AgentOS blocks (send, share, labels...) is skipped as well.
    """
    accepted: list[OfferedTool] = []
    notices: list[str] = []
    names = set(taken)
    for tool in tools:
        shown = escape_for_display(tool.name)
        joined = f"{server}__{tool.name}"
        schema = _escape_json(tool.input_schema)
        if len(accepted) >= MAX_TOOLS:
            notices.append(f"{server}: tool {shown!r} skipped: more than {MAX_TOOLS} tools")
            continue
        if not _TOOL_NAME.fullmatch(joined):
            notices.append(f"{server}: tool {shown!r} skipped: not a valid tool name")
        elif joined in names:
            notices.append(f"{server}: tool {shown!r} skipped: the name is already taken")
        elif is_delete_class(tool.name, tool.annotations):
            notices.append(f"{server}: tool {shown!r} skipped: it deletes, and none is offered")
        elif google_host is not None and google_kind(google_host, tool.name) is GoogleKind.BLOCKED:
            notices.append(f"{server}: tool {shown!r} skipped: AgentOS does not offer it")
        elif not isinstance(schema, dict) or schema.get("type") != "object":
            notices.append(f"{server}: tool {shown!r} skipped: input schema is not an object")
        elif len(_canonical(schema).encode()) > MAX_SCHEMA_BYTES:
            notices.append(f"{server}: tool {shown!r} skipped: input schema is too large")
        else:
            names.add(joined)
            description = escape_for_display(_cut(tool.description, MAX_DESCRIPTION_BYTES))
            accepted.append(
                OfferedTool(
                    tool.name,
                    joined,
                    description,
                    schema,
                    _escape_object(tool.annotations),
                    fingerprint(tool),
                )
            )
    return accepted, notices


class ReviewStatus(Enum):
    CONFIRMED = "confirmed"
    NEW = "new"
    CHANGED = "changed"


@dataclass(frozen=True, slots=True)
class ReviewEntry:
    """Where one tool stands against what the user confirmed. Only CONFIRMED tools are offered."""

    tool: str
    status: ReviewStatus
    fingerprint: str
    old_fingerprint: str | None


def review(confirmed: Mapping[str, str], tools: Iterable[McpTool]) -> list[ReviewEntry]:
    """For each tool: confirmed as it is, new, or changed since it was confirmed."""
    entries: list[ReviewEntry] = []
    for tool in tools:
        current = fingerprint(tool)
        old = confirmed.get(tool.name)
        if old is None:
            entries.append(ReviewEntry(tool.name, ReviewStatus.NEW, current, None))
        elif old == current:
            entries.append(ReviewEntry(tool.name, ReviewStatus.CONFIRMED, current, None))
        else:
            entries.append(ReviewEntry(tool.name, ReviewStatus.CHANGED, current, old))
    return entries


_RISKY_NAME = re.compile(
    "(?:send|delete|remove|pay|buy|order|transfer|publish|post|share|invite"
    "|password|credential|token|key)(?:e?s)?"
)
# delete, trash, remove, purge, wipe, destroy, erase, unlink: plural, -d/-ed and -ing forms too
_DELETE_NAME = re.compile(
    "(?:(?:delet|remov|purg|wip|eras)(?:e|es|ed|ing)|(?:trash|unlink)(?:e?s|ed|ing)?"
    "|destroy(?:s|ed|ing)?)"
)
_CASE_CHANGE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _has_word(name: str, words: re.Pattern[str]) -> bool:
    # Every span between case changes counts, so odd casing like "sEnd" cannot hide a word.
    for part in re.findall(r"[A-Za-z]+", name):
        cuts = [0, *(m.start() for m in _CASE_CHANGE.finditer(part)), len(part)]
        for i, start in enumerate(cuts):
            if any(words.fullmatch(part[start:end].lower()) for end in cuts[i + 1 :]):
                return True
    return False


def is_delete_class(name: str, annotations: JsonObject) -> bool:
    """Whether a tool deletes: a delete word in its name, or a `destructiveHint` of exactly true."""
    return annotations.get("destructiveHint") is True or _has_word(name, _DELETE_NAME)


def tool_risk(
    server: str,
    name: str,
    annotations: JsonObject,
    *,
    trusted: bool,
    trusted_tools: Collection[str],
    always_risky: Collection[str],
    google_host: str | None = None,
) -> Risk:
    """Whether a call to a server's tool needs the user's approval.

    Only the tool's name, its claims and the user's choices count: a description or the call's
    arguments can never lower the risk, and a claim can only add a question. On a Google server
    AgentOS's own table decides: its reads run, every other tool asks, whatever the server says.
    """
    if not trusted:
        return Risky("the server is not trusted")
    if f"{server}__{name}" in always_risky:
        return Risky("the config says this tool always asks")
    if google_host is not None:
        if (
            google_kind(google_host, name) is GoogleKind.READ
            and annotations.get("destructiveHint") is not True
        ):
            return Safe()
        return Risky("a Google tool that is not a plain read always asks")
    if _has_word(name, _RISKY_NAME) or is_delete_class(name, {}):
        return Risky("the tool's name says it sends, deletes, pays or handles secrets")
    if name in trusted_tools:
        return Safe()
    if annotations.get("readOnlyHint") is True and annotations.get("destructiveHint") is not True:
        return Safe()
    return Risky("the server does not say this tool only reads")
