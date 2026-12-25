"""Asking the user before a risky action. Only the user can answer (invariant 8)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from uuid import UUID

from agentos.core.elicitation import Question
from agentos.core.ids import TaskId, UserId


class UserChannel(Enum):
    """Where the user answered. There is no channel for API callers or sub-agents."""

    CLI = "cli"
    DESKTOP = "desktop"
    PHONE = "phone"
    WEB = "web"


class ApprovalAnswer(Enum):
    """How a request for approval ended."""

    APPROVED = "approved"
    DENIED = "denied"
    NO_APPROVER = "no_approver"
    CANCELLED = "cancelled"


class UserCancelled(Exception):
    """The user cancelled the task while being asked something. Nothing may catch and carry on."""


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """What the user is asked to approve: the exact action and why it needs asking."""

    id: UUID
    task: TaskId
    user: UserId
    tool: str
    summary: str
    reason: str
    agent: str = "main"  # which agent asks, for the dialog


@dataclass(frozen=True, slots=True)
class ApprovalDecision:
    """The answer, and which user gave it on which channel and device.

    `channel` is None when no device answered (the server cancelled the request).
    """

    answer: ApprovalAnswer
    user: UserId
    channel: UserChannel | None
    comment: str | None = None  # why the user said no, in their own words
    device: str | None = None  # the name of the answering device, when there is one


class Approver(Protocol):
    """Whatever puts a request to the user and returns their answer."""

    @property
    def channel(self) -> UserChannel | None:
        """Where this approver reaches the user; None if it has no single place."""
        ...

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Asks the user. Never answers on its own."""
        ...


class GrantAnswer(Enum):
    """How the user answered a question about a folder outside every grant."""

    READ_ONLY = "read_only"
    READ_WRITE = "read_write"
    ONCE = "once"
    NO = "no"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class GrantRequest:
    """The folder a call needs (resolved), and whether the call writes."""

    task: TaskId
    user: UserId
    path: str
    write: bool
    agent: str = "main"


class GrantAsker(Protocol):
    """Whatever puts a folder question to the user. Only its answer can grant (invariant 8).

    Without one, a folder outside every grant is a refusal.
    """

    async def ask(self, request: GrantRequest) -> GrantAnswer:
        """Asks the user; a yes is applied (saved, or held for one call) before this returns."""
        ...

    def release(self, request: GrantRequest) -> None:
        """Ends a grant given for one call only, whether the call worked or not."""
        ...


class QuestionReply(Enum):
    """How the user answered a server's question."""

    YES = "yes"
    ALWAYS = "always"  # yes, and skip this exact question from this server for the session
    NO = "no"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    """The user's reply, the choice if one was asked, and where they answered."""

    reply: QuestionReply
    channel: UserChannel
    choice: str | None = None


class QuestionAsker(Protocol):
    """Whatever puts a server's question to the user. Its answer is only data for the server."""

    async def ask(self, server: str, question: Question) -> QuestionAnswer:
        """Asks the user; a yes to an address has opened it before this returns."""
        ...

    def open_address(self, url: str) -> None:
        """Opens an address for a remembered yes; nothing is filled in."""
        ...
