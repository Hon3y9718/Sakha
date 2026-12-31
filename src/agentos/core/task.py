"""Tasks: one user request and its outcome."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Protocol
from uuid import UUID

from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId, UserId
from agentos.core.time import Clock, Timestamp

MAX_INPUT_BYTES = 100 * 1024

logger = logging.getLogger(__name__)


class Channel(Enum):
    """Where a user command came from."""

    CLI = "cli"
    API = "api"


@dataclass(frozen=True, slots=True)
class Sender:
    """The paired device or client that sent a task through the API."""

    name: str
    kind: DeviceKind
    device_id: int | None = field(default=None, compare=False)

    def is_same_device(self, other: Sender) -> bool:
        """Whether `other` is this very device, not a new one that reuses a revoked one's name."""
        return self == other and self.device_id == other.device_id


@dataclass(frozen=True, slots=True)
class UserCommand:
    """A command typed or spoken by the user; `sender` names the device or client for the API."""

    channel: Channel
    sender: Sender | None = None


@dataclass(frozen=True, slots=True)
class FromOrder:
    """A run of one of the user's standing orders."""

    order_id: UUID
    name: str

    @property
    def sender(self) -> None:
        """No paired device or client sent an order's run."""
        return None


type Origin = UserCommand | FromOrder


@dataclass(frozen=True, slots=True)
class Running:
    """Still being worked on."""


@dataclass(frozen=True, slots=True)
class Succeeded:
    """Finished with a reply to the user; `denied` says what the user refused on the way, if so."""

    reply: str
    denied: str | None = None


@dataclass(frozen=True, slots=True)
class Failed:
    """Stopped by an error."""

    reason: str


@dataclass(frozen=True, slots=True)
class Cancelled:
    """Stopped by the user."""


type TaskStatus = Running | Succeeded | Failed | Cancelled


class TaskError(Exception):
    """A task could not be created or finished."""


class EmptyInputError(TaskError):
    """The input is empty or only whitespace."""


class InvalidInputError(TaskError):
    """The input is not valid text (for example a lone surrogate)."""


class InputTooLargeError(TaskError):
    """The input is over `MAX_INPUT_BYTES`."""

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"task input is {size} bytes, more than the {limit} byte limit")
        self.size = size
        self.max = limit


class NotTerminalError(TaskError):
    """A task can only finish with a terminal status."""


class AlreadyFinishedError(TaskError):
    """The task is already finished."""


def check_input(text: str) -> None:
    """Raises a `TaskError` if `text` is empty, whitespace-only, oversized or not valid text."""
    try:
        size = len(text.encode())
    except UnicodeEncodeError:
        raise InvalidInputError("task input is not valid text") from None
    if size > MAX_INPUT_BYTES:
        raise InputTooLargeError(size, MAX_INPUT_BYTES)
    if not text.strip():
        raise EmptyInputError("task input is empty")


@dataclass(frozen=True, slots=True)
class Task:
    """One user request and its outcome."""

    id: TaskId
    user: UserId
    origin: Origin
    input: str
    status: TaskStatus
    created_at: Timestamp
    finished_at: Timestamp | None

    @classmethod
    def new(cls, user: UserId, origin: Origin, text: str, clock: Clock) -> Task:
        """Creates a running task. Rejects empty, whitespace-only and oversized input."""
        check_input(text)
        return cls(
            id=TaskId.new(),
            user=user,
            origin=origin,
            input=text,
            status=Running(),
            created_at=clock.now(),
            finished_at=None,
        )

    def finish(self, status: TaskStatus, clock: Clock) -> Task:
        """Returns the task finished with a terminal status. A task finishes only once."""
        if not isinstance(self.status, Running):
            raise AlreadyFinishedError("task is already finished")
        if isinstance(status, Running):
            raise NotTerminalError("a task can only finish with a terminal status")
        now = clock.now()
        if now < self.created_at:
            logger.warning(
                "clock moved back before task %s finished: created_at=%d, now=%d; "
                "finished_at clamped to created_at",
                self.id,
                self.created_at.millis,
                now.millis,
            )
            now = self.created_at
        return replace(self, status=status, finished_at=now)


class TaskStoreError(Exception):
    """A task record could not be stored or read."""


class TaskStore(Protocol):
    """Where task records are kept."""

    def insert(self, task: Task) -> None:
        """Stores a new task, or raises `TaskStoreError`."""
        ...

    def finish(self, task: Task) -> None:
        """Records a finished task's outcome once, or raises `TaskStoreError`."""
        ...

    def recent(self, user: UserId, limit: int) -> list[Task]:
        """That user's tasks, newest first, at most `limit`."""
        ...
