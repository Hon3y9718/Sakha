"""Handing a coding task to an installed coding agent: the request, what the user approves, and
the interface each agent's adapter implements. No I/O."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId

type CodingAgentName = Literal["claude", "codex"]

# Words that switch off an agent's approvals or sandbox wholesale; never on a command line.
FORBIDDEN_FLAGS = frozenset(
    {
        "--dangerously-skip-permissions",
        "--allow-dangerously-skip-permissions",
        "--dangerously-bypass-approvals-and-sandbox",
        "--yolo",
        "--full-auto",
        "--approve-for-me",
    }
)
_PERMISSION_MODE = "--permission-mode"
_FORBIDDEN_MODES = frozenset({"bypassPermissions", "auto"})


@dataclass(frozen=True, slots=True)
class DelegationRequest:
    """One hand-off. `budget_usd` is None when the agent reports no cost, so no money limit."""

    agent: CodingAgentName
    title: str
    project: str
    branch: str
    prompt: str
    hosts: tuple[str, ...]
    timeout_secs: int
    max_turns: int
    budget_usd: Decimal | None


@dataclass(frozen=True, slots=True)
class AgentAction:
    """A tool use the agent reports."""

    tool: str
    brief: str


@dataclass(frozen=True, slots=True)
class AgentText:
    """The agent's own words."""

    text: str


@dataclass(frozen=True, slots=True)
class AgentTurn:
    """One turn ended; the runtime counts these against the turn limit."""


@dataclass(frozen=True, slots=True)
class AgentFinished:
    """The final event."""

    ok: bool
    summary: str
    turns: int | None
    cost_usd: Decimal | None
    detail: str


@dataclass(frozen=True, slots=True)
class Unparsed:
    """A line that could not be read; plain text, never acted on."""

    text: str


type AgentEvent = AgentAction | AgentText | AgentTurn | AgentFinished | Unparsed


class CodingAgent(Protocol):
    """What an adapter provides for one coding agent."""

    @property
    def name(self) -> CodingAgentName: ...

    @property
    def title(self) -> str: ...

    @property
    def hosts(self) -> tuple[str, ...]:
        """The model API hosts it needs."""
        ...

    @property
    def reports_cost(self) -> bool: ...

    def command_line(self, request: DelegationRequest, *, program: str) -> tuple[str, ...]: ...

    def environment(self, *, config_dir: str) -> dict[str, str]:
        """Only the agent's own variables; the tool adds the scrubbed shell ones."""
        ...

    def read_line(self, line: str) -> tuple[AgentEvent, ...]: ...


def branch_for(task_id: TaskId) -> str:
    """The branch the work lands on."""
    return f"agentos/{task_id}"


def forbidden_in(command: Sequence[str]) -> tuple[str, ...]:
    """The words of `command` that switch off the agent's approvals or sandbox."""
    found: list[str] = []
    for index, word in enumerate(command):
        flag, _, value = word.partition("=")
        if flag in FORBIDDEN_FLAGS:
            found.append(word)
        elif flag == _PERMISSION_MODE:
            mode = (
                value if "=" in word else (command[index + 1] if index + 1 < len(command) else "")
            )
            if mode in _FORBIDDEN_MODES:
                found.append(f"{_PERMISSION_MODE} {mode}")
    return tuple(found)


def _limit_text(request: DelegationRequest) -> str:
    minutes = request.timeout_secs // 60
    base = f"Time limit: {minutes} minutes. Turn limit: {request.max_turns} turns."
    if request.budget_usd is None:
        return (
            f"{base}\nMoney limit: none. "
            "This agent reports no cost, so only time and turns limit it."
        )
    return f"{base}\nMoney limit: ${request.budget_usd:f}."


def approval_text(request: DelegationRequest) -> str:
    """What the user approves, ending with the whole prompt."""
    hosts = ", ".join(escape_for_display(h) for h in request.hosts)
    return (
        f"Hand this task to {escape_for_display(request.title)}.\n"
        f"Project folder: {escape_for_display(request.project)}\n"
        f"Branch: {escape_for_display(request.branch)}\n"
        f"It may reach: {hosts}. Any other address is asked first.\n"
        f"{_limit_text(request)}\n"
        f"Prompt, in full:\n{escape_for_display(request.prompt, keep_layout=True)}"
    )
