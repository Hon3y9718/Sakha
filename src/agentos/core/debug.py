"""The debug file's contents: a plain-words timeline, the raw events and the redacted config.

Pure functions over data the caller has already gathered. By default (summary) the text of
requests, tool arguments, tool output and replies is replaced by its size and a short hash;
`full` keeps it. Everything is redacted, and the timeline also escapes hiding characters.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import cast

from agentos.core.audit import AuditEvent
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.secrets import REDACTED, Redactor
from agentos.core.time import Timestamp

_HASH_CHARS = 12
# Top-level detail fields that name what happened and never carry what the user's data said.
_PLAIN_FIELDS = frozenset(
    {
        "tool",
        "rule",
        "reason",
        "model",
        "provider",
        "tokens_in",
        "tokens_out",
        "latency_ms",
        "cost",
        "stop_reason",
        "answer",
        "user",
        "channel",
        "device",
        "status",
        "error",
        "result",
        "approval",
        "attempt",
        "phase",
        "origin",
    }
)
_SECRET_KEY = re.compile(r"key|token|secret|password|passwd|cookie|credential|auth", re.IGNORECASE)
_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_ERROR_LEVELS = frozenset({"ERROR", "CRITICAL"})


class DebugLevel(Enum):
    """How much of the user's own text the debug file holds."""

    SUMMARY = "summary"
    FULL = "full"


@dataclass(frozen=True, slots=True)
class LogLine:
    """One log record of a task, as plain data."""

    at: Timestamp
    level: str
    logger: str
    event: str
    task: str | None
    step: int | None
    message: str
    fields: JsonObject


@dataclass(frozen=True, slots=True)
class TaskTrace:
    """Everything recorded about one task: its audit events in order and its log lines."""

    task: TaskId
    events: Sequence[AuditEvent]
    logs: Sequence[LogLine]


def timeline_markdown(traces: Sequence[TaskTrace], level: DebugLevel, redactor: Redactor) -> str:
    """The text of `timeline.md`: every step of each task in order, in plain words."""
    shaper = _Shaper(level, redactor)
    lines = ["# Debug timeline", "", f"Level: {level.value}"]
    for trace in traces:
        lines += ["", f"## Task {shaper.shown(str(trace.task))}", ""]
        lines += [f"{n}. {step}" for n, step in enumerate(_steps(trace, shaper), start=1)]
    return "\n".join(lines) + "\n"


def events_jsonl(traces: Sequence[TaskTrace], level: DebugLevel, redactor: Redactor) -> str:
    """The text of `events.jsonl`: the raw audit events and log lines, one JSON object a line."""
    shaper = _Shaper(level, redactor)
    records = [shaper.record(item) for trace in traces for _, item in _merged(trace)]
    return "".join(json.dumps(record) + "\n" for record in records)


def redacted_config(config_text: str, redactor: Redactor) -> str:
    """The text of `config.redacted.toml`: the config with every secret value removed.

    `[secrets]` keeps the environment variable names only. A file that cannot be read as TOML
    is left out whole rather than guessed at.
    """
    try:
        data = tomllib.loads(config_text)
    except tomllib.TOMLDecodeError:
        return "# the config file could not be read as TOML, so its text is left out\n"
    secrets = data.pop("secrets", None)
    if isinstance(secrets, dict):
        names = {
            key: value if isinstance(value, str) and _ENV_NAME.fullmatch(value) else REDACTED
            for key, value in cast("dict[str, object]", secrets).items()
        }
        data["secrets"] = names
    lines: list[str] = []
    _emit_table(data, "", lines)
    return redactor.redact("\n".join(lines).strip() + "\n")


def _emit_table(table: dict[str, object], path: str, lines: list[str]) -> None:
    subtables = {k: cast("dict[str, object]", v) for k, v in table.items() if isinstance(v, dict)}
    if path:
        lines += ["", f"[{path}]"]
    for key, value in table.items():
        if key not in subtables:
            shown = REDACTED if _SECRET_KEY.search(key) and path != "secrets" else value
            lines.append(f"{_key(key)} = {_value(shown)}")
    for key, value in subtables.items():
        _emit_table(value, f"{path}.{_key(key)}" if path else _key(key), lines)


def _key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_value(item) for item in cast("list[object]", value)) + "]"
    if isinstance(value, dict):
        items = cast("dict[str, object]", value).items()
        return "{" + ", ".join(f"{_key(k)} = {_value(v)}" for k, v in items) + "}"
    if isinstance(value, (datetime,)) or hasattr(value, "isoformat"):
        return cast("datetime", value).isoformat()
    return repr(value)


type _Item = AuditEvent | LogLine


def _merged(trace: TaskTrace) -> list[tuple[int, _Item]]:
    """Audit events and log lines in time order; an audit event comes first at a tie."""
    items: list[tuple[int, int, int, _Item]] = []
    items += [(e.at.millis, 0, i, e) for i, e in enumerate(trace.events)]
    items += [(line.at.millis, 1, i, line) for i, line in enumerate(trace.logs)]
    return [(at, item) for at, _, _, item in sorted(items, key=lambda t: t[:3])]


class _Shaper:
    """Applies the level and the redactor to recorded values."""

    def __init__(self, level: DebugLevel, redactor: Redactor) -> None:
        self._full = level is DebugLevel.FULL
        self._redactor = redactor

    def shown(self, text: str) -> str:
        """Redacted and escaped, ready to put in a timeline line."""
        return escape_for_display(self._redactor.redact(text))

    def shown_raw(self, text: str) -> str:
        """The redacted text, so a size is that of what could be shown."""
        return self._redactor.redact(text)

    def text(self, text: str) -> str:
        """User text: itself at full level, its size and hash in a summary."""
        redacted = self._redactor.redact(text)
        if self._full:
            return redacted
        digest = hashlib.sha256(redacted.encode()).hexdigest()[:_HASH_CHARS]
        return f"[{len(redacted)} chars, #{digest}]"

    def value(self, value: JsonValue) -> JsonValue:
        """A redacted JSON value; in a summary every string in it becomes size and hash."""
        if self._full:
            return self._redactor.redact_json(value)
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.value(item) for item in value]
        if isinstance(value, dict):
            return {self._redactor.redact(k): self.value(v) for k, v in value.items()}
        return value

    def detail(self, detail: JsonObject) -> JsonObject:
        """A detail object; in a summary only the plain scalar fields keep their text."""
        if self._full:
            return cast("JsonObject", self._redactor.redact_json(detail))
        return {
            self._redactor.redact(key): (
                self._redactor.redact_json(item)
                if key in _PLAIN_FIELDS and not isinstance(item, (list, dict))
                else self.value(item)
            )
            for key, item in detail.items()
        }

    def record(self, item: _Item) -> JsonObject:
        """The raw record of an audit event or a log line."""
        redact = self._redactor.redact
        if isinstance(item, AuditEvent):
            return {
                "source": "audit",
                "task": redact(str(item.task)),
                "id": str(item.id),
                "at": item.at.millis,
                "user": redact(item.user.value),
                "actor": {"kind": item.actor.kind, "name": redact(item.actor.name)},
                "kind": item.kind,
                "outcome": item.outcome,
                "detail": self.detail(item.detail),
            }
        return {
            "source": "log",
            "task": None if item.task is None else redact(item.task),
            "at": item.at.millis,
            "level": redact(item.level),
            "logger": redact(item.logger),
            "event": redact(item.event),
            "step": item.step,
            "message": self.text(item.message),
            "fields": self.detail(item.fields),
        }


def _steps(trace: TaskTrace, shaper: _Shaper) -> list[str]:
    paid = [
        shaper.detail(line.fields)
        for line in trace.logs
        if line.event == "model_call" and line.fields.get("result", "ok") == "ok"
    ]
    model_calls = 0
    steps: list[str] = []
    for at, item in _merged(trace):
        when = datetime.fromtimestamp(at / 1000, UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        if isinstance(item, AuditEvent):
            extra = (
                paid[model_calls] if item.kind == "model_call" and model_calls < len(paid) else {}
            )
            model_calls += item.kind == "model_call"
            text = _audit_step(item, shaper.detail(item.detail), extra, shaper)
        elif (text := _log_step(item, shaper)) is None:
            continue
        steps.append(f"{when} UTC: {text}")
    return steps


def _gate(detail: JsonObject, shaper: _Shaper) -> str:
    rule, reason = detail.get("rule"), detail.get("reason")
    rule_text = "rule not recorded" if rule is None else f"rule {shaper.shown(str(rule))}"
    reason_text = "reason not recorded" if reason is None else shaper.shown(str(reason))
    return f"{rule_text}, reason: {reason_text}"


def _json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False)


def _audit_step(event: AuditEvent, d: JsonObject, extra: JsonObject, shaper: _Shaper) -> str:
    shown: Callable[[JsonValue | None, str], str] = lambda v, default: (  # noqa: E731
        default if v is None else shaper.shown(str(v))
    )
    tool = shown(d.get("tool"), "unknown tool")
    match event.kind:
        case "task_started":
            return f"Request from the user: {escape_for_display(_json(d.get('input')))}"
        case "model_call":
            line = (
                f"Model call to {shown(d.get('model'), 'unknown model')}: "
                f"{shown(d.get('tokens_in'), 'unknown')} tokens in, "
                f"{shown(d.get('tokens_out'), 'unknown')} tokens out, "
                f"{shown(d.get('latency_ms'), 'unknown')} ms"
            )
            cost = d.get("cost", extra.get("cost"))
            stop = d.get("stop_reason", extra.get("stop_reason"))
            line += "" if cost is None else f", cost {shown(cost, '')}"
            return line + ("" if stop is None else f", stopped: {shown(stop, '')}")
        case "tool_rejected":
            return f"The gate refused {tool} ({_gate(d, shaper)})"
        case "approval_requested":
            return (
                f"The gate asked for approval of {tool} ({_gate(d, shaper)}); "
                f"asked: {shown(d.get('summary'), 'not recorded')}"
            )
        case "tool_called":
            args = escape_for_display(_json(d.get("args")))
            return f"The gate allowed {tool} ({_gate(d, shaper)}); arguments: {args}"
        case "tool_returned":
            return _returned(event, d, tool, shaper)
        case "approval_answered":
            return _answer(d, shown)
        case "task_finished":
            return _finished(d, shown)
        case _:
            kind = escape_for_display(event.kind)
            return f"{kind} ({event.outcome}): {escape_for_display(_json(d))}"


def _returned(event: AuditEvent, d: JsonObject, tool: str, shaper: _Shaper) -> str:
    raw = event.detail.get("output")
    if not isinstance(raw, str):
        failure = d.get("error")
        suffix = "" if failure is None else f" ({shaper.shown(str(failure))})"
        return f"{tool} returned {event.outcome}, no output recorded{suffix}"
    size = len(shaper.shown_raw(raw))
    line = f"{tool} returned {event.outcome}, result size {size} chars"
    return f"{line}: {escape_for_display(str(d['output']))}"


def _answer(d: JsonObject, shown: Callable[[JsonValue | None, str], str]) -> str:
    line = f"Approval {shown(d.get('answer'), 'unknown')} by {shown(d.get('user'), 'unknown')}"
    if (channel := d.get("channel")) is not None:
        line += f" through {shown(channel, '')}"
    if (device := d.get("device")) is not None:
        line += f" on device {shown(device, '')}"
    for key in ("reason", "comment"):
        if (value := d.get(key)) is not None:
            line += f"; {key}: {shown(value, '')}"
    return line


def _finished(d: JsonObject, shown: Callable[[JsonValue | None, str], str]) -> str:
    line = f"Task {shown(d.get('status'), 'ended')}"
    reason = d.get("reason")
    return line if reason is None else f"{line}: {shown(reason, '')}"


def _log_step(line: LogLine, shaper: _Shaper) -> str | None:
    fields = escape_for_display(_json(shaper.detail(line.fields)))
    message = escape_for_display(shaper.text(line.message))
    if line.event == "retry":
        return f"Retry ({shaper.shown(line.logger)}): {message}; details: {fields}"
    if line.level in _ERROR_LEVELS or line.fields.get("result") == "error":
        where = f"{shaper.shown(line.event)} ({shaper.shown(line.logger)})"
        return f"Error in {where}: {message}; details: {fields}"
    return None
