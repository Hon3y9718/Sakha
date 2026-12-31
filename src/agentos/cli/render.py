"""What each thing the agent reports looks like on screen, as plain data."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from agentos.core.audit import AuditEvent
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonValue
from agentos.core.reporter import AgentEvent, ModelSaid, TaskFinished, ToolFinished, ToolStarted
from agentos.core.task import Cancelled, Failed


@dataclass(frozen=True, slots=True)
class Say:
    """The model's reply text (it may span lines)."""

    text: str


@dataclass(frozen=True, slots=True)
class ToolLine:
    """A tool call: its name and a one-line summary."""

    name: str
    summary: str


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What a tool call came to, on one line."""

    brief: str
    ok: bool


@dataclass(frozen=True, slots=True)
class Failure:
    """A task that failed, with why, on one line."""

    reason: str


@dataclass(frozen=True, slots=True)
class Interrupted:
    """A task the user stopped."""


@dataclass(frozen=True, slots=True)
class Private:
    """Lines for the user alone (a pairing code): drawn once, kept in no record."""

    text: str


type Block = Say | ToolLine | ToolResult | Failure | Interrupted | Private


_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]*)\)")


def _show_links(markdown: str) -> str:
    """`[text](address)` as `text (address)`, so the widget never hides where a link goes."""
    while (shown := _LINK.sub(r"\1 (\2)", markdown)) != markdown:
        markdown = shown
    return markdown


def block_for(event: AgentEvent) -> Block | None:
    """What to draw for an event, or None if it draws nothing."""
    match event:
        case ModelSaid(text=text):
            return Say(_show_links(escape_for_display(text, keep_layout=True)))
        case ToolStarted(tool=tool, summary=summary):
            return ToolLine(escape_for_display(tool), escape_for_display(summary))
        case ToolFinished(ok=ok, brief=brief):
            return ToolResult(escape_for_display(brief), ok)
        case TaskFinished(status=Failed(reason=reason)):
            return Failure(escape_for_display(reason))
        case TaskFinished(status=Cancelled()):
            return Interrupted()
        case _:
            return None


def _indented(label: str, text: JsonValue) -> list[str]:
    shown = escape_for_display(text if isinstance(text, str) else "", keep_layout=True)
    return [f"  {label}:", *(f"    {line}" for line in shown.split("\n"))]


def transcript_lines(events: Sequence[AuditEvent]) -> list[str]:
    """Every tool call of a task with its full input and output, as audit events hold them."""
    lines: list[str] = []
    for event in events:
        detail = event.detail
        tool = escape_for_display(str(detail.get("tool", "")))
        if event.kind == "tool_called":
            arguments = json.dumps(detail.get("args"), sort_keys=True, ensure_ascii=False)
            lines += [f"> {tool}", *_indented("input", arguments)]
        elif event.kind == "tool_returned":
            label = "failed" if event.outcome == "error" else "output"
            lines += _indented(label, detail.get("output", detail.get("error")))
        elif event.kind == "tool_rejected":
            lines += [f"> {tool}", *_indented("refused", detail.get("reason"))]
    return lines
