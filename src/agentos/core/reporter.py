"""What the agent loop tells the user interface while it works. Events are frozen data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agentos.core.approval import ApprovalAnswer
from agentos.core.ids import TaskId
from agentos.core.task import TaskStatus


@dataclass(frozen=True, slots=True)
class _Where:
    task: TaskId
    agent: str
    step: int  # 0 before the first model call, then 1, 2, ...


@dataclass(frozen=True, slots=True)
class TaskStarted(_Where):
    """The task began. `text` is the user's request, redacted."""

    text: str


@dataclass(frozen=True, slots=True)
class ModelCalled(_Where):
    """A model call finished, with the tokens it used."""

    tokens_in: int
    tokens_out: int


@dataclass(frozen=True, slots=True)
class ModelSaying(_Where):
    """One more piece of the model's reply, redacted, as it arrives. Only when streaming."""

    text: str


@dataclass(frozen=True, slots=True)
class ModelSaid(_Where):
    """The model's text for this step, redacted. Streaming will send it in pieces."""

    text: str


@dataclass(frozen=True, slots=True)
class ToolStarted(_Where):
    """A tool call is under way: its id, the tool, and the tool's own description of it."""

    call_id: str
    tool: str
    summary: str


@dataclass(frozen=True, slots=True)
class ApprovalAsked(_Where):
    """The user is being asked to approve this call."""

    call_id: str
    tool: str
    summary: str
    reason: str


@dataclass(frozen=True, slots=True)
class ApprovalAnswered(_Where):
    """How the user answered, with the comment they gave on a denial (empty if none)."""

    call_id: str
    answer: ApprovalAnswer
    comment: str


@dataclass(frozen=True, slots=True)
class ToolFinished(_Where):
    """A call ended: whether it worked and a one-line brief of what came back."""

    call_id: str
    tool: str
    ok: bool
    brief: str


@dataclass(frozen=True, slots=True)
class TaskFinished(_Where):
    """The task ended with this status."""

    status: TaskStatus


type AgentEvent = (
    TaskStarted
    | ModelCalled
    | ModelSaying
    | ModelSaid
    | ToolStarted
    | ApprovalAsked
    | ApprovalAnswered
    | ToolFinished
    | TaskFinished
)


class Reporter(Protocol):
    """Receives events as they happen. It can only watch: it holds nothing it could change."""

    def report(self, event: AgentEvent) -> None:
        """Takes one event. Must be quick; the loop waits for it."""
        ...


class _Ignore:
    def report(self, event: AgentEvent) -> None:
        """Does nothing."""


IGNORE: Reporter = _Ignore()
