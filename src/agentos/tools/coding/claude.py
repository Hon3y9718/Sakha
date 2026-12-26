"""Claude Code as a coding agent: its command line, its environment and its stream-json output."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, ValidationError

from agentos.core.delegation import (
    AgentAction,
    AgentEvent,
    AgentFinished,
    AgentText,
    AgentTurn,
    CodingAgentName,
    DelegationRequest,
    Unparsed,
)
from agentos.core.escape import escape_for_display

_BRIEF_LIMIT = 200
# The input fields that say what a tool use is about, most telling first.
_BRIEF_KEYS = ("file_path", "path", "command", "pattern")


class _Model(BaseModel):
    # Unknown keys are tolerated (the format grows); wrong types are not.
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class _TextBlock(_Model):
    type: Literal["text"]
    text: str


class _ToolUseBlock(_Model):
    type: Literal["tool_use"]
    name: str
    input: dict[str, object] = {}


class _OtherBlock(_Model):
    type: str


def _block_kind(value: object) -> str:
    kind = (
        cast(dict[str, object], value).get("type")
        if isinstance(value, dict)
        else getattr(value, "type", None)
    )
    return kind if kind in ("text", "tool_use") else "other"  # pyright: ignore[reportReturnType]


type _Block = Annotated[
    Annotated[_TextBlock, Tag("text")]
    | Annotated[_ToolUseBlock, Tag("tool_use")]
    | Annotated[_OtherBlock, Tag("other")],
    Discriminator(_block_kind),
]


class _Message(_Model):
    content: list[_Block]


class _Assistant(_Model):
    type: Literal["assistant"]
    message: _Message


class _Result(_Model):
    type: Literal["result"]
    subtype: str
    is_error: bool = False
    result: str = ""
    num_turns: int | None = None
    total_cost_usd: Annotated[float, Field(allow_inf_nan=False)] | None = None


class _Quiet(_Model):
    type: Literal["system", "user"]


def _brief(tool_input: dict[str, object]) -> str:
    for key in _BRIEF_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str):
            return escape_for_display(value)[:_BRIEF_LIMIT]
    return ""


def _assistant_events(line: _Assistant) -> tuple[AgentEvent, ...]:
    events: list[AgentEvent] = []
    for block in line.message.content:
        if isinstance(block, _TextBlock):
            events.append(AgentText(block.text))
        elif isinstance(block, _ToolUseBlock):
            events.append(AgentAction(block.name, _brief(block.input)))
    events.append(AgentTurn())
    return tuple(events)


def _finished(line: _Result) -> AgentFinished:
    cost = None if line.total_cost_usd is None else Decimal(str(line.total_cost_usd))
    return AgentFinished(
        ok=line.subtype == "success" and not line.is_error,
        summary=line.result,
        turns=line.num_turns,
        cost_usd=cost,
        detail=line.subtype,
    )


class ClaudeCode:
    """Claude Code run non-interactively; every approval it would ask is refused, not answered."""

    name: CodingAgentName = "claude"
    title = "Claude Code"
    hosts = ("api.anthropic.com",)
    reports_cost = True

    def command_line(self, request: DelegationRequest, *, program: str) -> tuple[str, ...]:
        budget = (
            () if request.budget_usd is None else ("--max-budget-usd", f"{request.budget_usd:f}")
        )
        return (
            program,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "dontAsk",
            "--permission-prompts",
            "none",
            "--allowedTools=Read,Edit,Write,Glob,Grep,Bash",
            "--setting-sources",
            "user",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--max-turns",
            str(request.max_turns),
            *budget,
            "--",
            request.prompt,
        )

    def environment(self, *, config_dir: str) -> dict[str, str]:
        return {
            "CLAUDE_CONFIG_DIR": config_dir,
            "DISABLE_TELEMETRY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
        }

    def read_line(self, line: str) -> tuple[AgentEvent, ...]:
        """The events one output line holds; a line that does not read is kept as plain text."""
        try:
            data: object = json.loads(line)
            kind = cast(dict[str, object], data).get("type") if isinstance(data, dict) else None
            if kind == "assistant":
                return _assistant_events(_Assistant.model_validate(data))
            if kind == "result":
                return (_finished(_Result.model_validate(data)),)
            if kind in ("system", "user"):
                _Quiet.model_validate(data)
                return ()
        except ValueError, RecursionError, ValidationError:
            pass
        return (Unparsed(line),)
