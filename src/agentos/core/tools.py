"""What a tool looks like to the permission gate, and the registry of known tools."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

from agentos.core.approval import ApprovalDecision
from agentos.core.elicitation import Question
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolSpec
from agentos.core.task import Origin

_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


class ToolError(Exception):
    """A tool or the tool registry could not do what was asked."""


@dataclass(frozen=True, slots=True)
class Safe:
    """A call that is safe to run without asking."""


@dataclass(frozen=True, slots=True)
class Risky:
    """A call that needs the user's approval, and why."""

    reason: str


@dataclass(frozen=True, slots=True)
class Refused:
    """A call that must not run, and why. The user is not asked: the gate rejects it."""

    reason: str


type Risk = Safe | Risky | Refused


@dataclass(frozen=True, slots=True)
class BuiltIn:
    """A tool that ships with AgentOS."""


@dataclass(frozen=True, slots=True)
class External:
    """A tool provided by an outside server (MCP). Its risk claims are not trusted."""

    server: str


type ToolSource = BuiltIn | External


@dataclass(frozen=True, slots=True)
class ToolOutput:
    """What a tool produced: a version for the model (capped) and the full one for the audit log."""

    for_model: str
    for_audit: str
    brief: str = ""  # one line for the user interface ("Read 12 lines"); empty means first line
    audit_fields: tuple[tuple[str, str], ...] = ()  # extra named values for the audit record


class Tool(Protocol):
    """A tool the agent can call."""

    @property
    def name(self) -> str:
        """The unique name the model uses to call it."""
        ...

    @property
    def description(self) -> str:
        """What the tool does, as the model reads it."""
        ...

    @property
    def input_schema(self) -> JsonObject:
        """JSON Schema of the arguments."""
        ...

    @property
    def source(self) -> ToolSource:
        """Where the tool comes from."""
        ...

    def assess(self, args: JsonObject) -> Risk:
        """How risky this call is, judged from the actual arguments. May raise."""
        ...

    def describe(self, args: JsonObject) -> str:
        """The exact action, in words, that the user is asked to approve."""
        ...

    async def run(self, args: JsonObject) -> ToolOutput:
        """Runs the call. May raise `ToolError` with a message safe to show the model."""
        ...


class NetworkAsker(Protocol):
    """Lets a tool ask the user whether a command may reach a network address, mid-run."""

    async def allow_network(
        self, host: str, port: int | None, note: str, timeout_secs: float
    ) -> bool:
        """True if the user allows this one address for this one call; False if not or no answer."""
        ...


# Set by the agent for the call now running, so a tool can ask without being handed the user.
network_asker: ContextVar[NetworkAsker | None] = ContextVar("network_asker", default=None)


class ServerQuestionAsker(Protocol):
    """Lets a tool put an outside server's question to the user, mid-run.

    It only gives back the JSON result for the server; it cannot answer an approval or confirm a
    tool (invariant 8).
    """

    async def ask(self, server: str, question: Question) -> JsonObject:
        """The result to send the server: accept (with the choice), decline or cancel."""
        ...


# Set by the agent for the call now running, like `network_asker`.
server_question_asker: ContextVar[ServerQuestionAsker | None] = ContextVar(
    "server_question_asker", default=None
)


@dataclass(slots=True)
class CallContext:
    """Which task and agent a tool call belongs to, and the approval that let it run.

    Set by the agent for the call now running, so a tool that must not run for every kind of task
    (it changes settings, say) can check where the task came from. `approval` stays None until the
    user has answered yes.
    """

    origin: Origin
    agent: str
    approval: ApprovalDecision | None = None


call_context: ContextVar[CallContext | None] = ContextVar("call_context", default=None)


# Shows a line to the user alone, on the channel the task came from: it is never recorded, sent
# to the model or replayed. Set by the channel for the task now running; None when it cannot.
user_display: ContextVar[Callable[[str], None] | None] = ContextVar("user_display", default=None)


class ToolRegistry:
    """The tools the agent knows about, by name."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """Adds a tool. The name must be valid and not already taken."""
        if not _NAME.fullmatch(tool.name):
            raise ToolError(f"tool name {tool.name!r} must be 1 to 64 letters, digits, _ or -")
        if tool.name in self._tools:
            raise ToolError(f"a tool named {tool.name!r} is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        """The tool with this name, or None."""
        return self._tools.get(name)

    def names(self) -> tuple[str, ...]:
        """The names of the registered tools, in the order they were added."""
        return tuple(self._tools)

    def specs(self) -> tuple[ToolSpec, ...]:
        """How every registered tool is described to the model."""
        return tuple(ToolSpec(t.name, t.description, t.input_schema) for t in self._tools.values())
