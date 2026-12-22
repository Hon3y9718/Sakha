"""What each thing the agent reports looks like on screen, as plain data."""

from __future__ import annotations

from dataclasses import dataclass

from agentos.core.escape import escape_for_display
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


type Block = Say | ToolLine | ToolResult | Failure | Interrupted


def block_for(event: AgentEvent) -> Block | None:
    """What to draw for an event, or None if it draws nothing."""
    match event:
        case ModelSaid(text=text):
            return Say(escape_for_display(text, keep_layout=True))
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
