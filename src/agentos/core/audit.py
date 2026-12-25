"""The audit trail: what every agent action looked like, who did it, and how it ended."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Timestamp

_KIND = re.compile(r"[a-z][a-z0-9_]{0,63}")

type ActorKind = Literal["user", "agent", "system", "device", "client"]
type Outcome = Literal["ok", "denied", "error"]


class AuditError(Exception):
    """An audit event could not be created or stored. The action it describes must not run."""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who did it: the user, an agent (by name) or the system itself."""

    kind: ActorKind
    name: str


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """One thing that happened. `kind` is a short name such as `tool_called`."""

    id: UUID
    at: Timestamp
    user: UserId
    task: TaskId | None
    actor: Actor
    kind: str
    outcome: Outcome
    detail: JsonObject

    def __post_init__(self) -> None:
        if not _KIND.fullmatch(self.kind):
            raise AuditError(
                f"event kind {self.kind!r} must be 1 to 64 lowercase letters, digits or _, "
                "starting with a letter"
            )


class AuditLog(Protocol):
    """Where audit events are recorded. Append-only."""

    def append(self, event: AuditEvent) -> None:
        """Stores the event, or raises `AuditError` and stores nothing."""
        ...

    def for_task(self, task: TaskId) -> list[AuditEvent]:
        """That task's events, in the order they were appended."""
        ...

    def without_task(self) -> list[AuditEvent]:
        """The events that belong to no task (a setting changed in the chat), in order."""
        ...
