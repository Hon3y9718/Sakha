"""Standing orders: a command the user gave in advance, to run on a schedule."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from uuid import UUID, uuid7

from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.schedule import ScheduleError, parse_schedule
from agentos.core.task import TaskError, check_input
from agentos.core.time import Clock, Timestamp

MAX_NAME_CHARS = 40
# Only the shape is checked here; the caller that opens the zone files rejects unknown names.
_ZONE = re.compile(r"[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}", re.ASCII)
_MAX_ZONE_CHARS = 64


class OrderError(ValueError):
    """An order field is not acceptable. The message names the field, never the hidden text."""


class OrderStoreError(Exception):
    """An order record could not be stored or read."""


@dataclass(frozen=True, slots=True)
class StandingOrder:
    """What to do, and when. The schedule is kept as its canonical text."""

    id: UUID
    user: UserId
    name: str
    text: str
    schedule: str
    zone: str
    enabled: bool
    created_at: Timestamp

    @classmethod
    def new(
        cls, user: UserId, name: str, text: str, schedule: str, zone: str, clock: Clock
    ) -> StandingOrder:
        """Creates an enabled order, or raises `OrderError` naming the bad field."""
        if not _plain_name(name):
            raise OrderError(
                f"the name must be 1 to {MAX_NAME_CHARS} printable characters "
                f"with no space at either end, not {escape_for_display(name)[:80]!r}"
            )
        try:
            check_input(text)
        except TaskError as error:
            raise OrderError(f"the text is not acceptable: {error}") from None
        try:
            canonical = str(parse_schedule(schedule))
        except ScheduleError as error:
            raise OrderError(f"the schedule is not acceptable: {error}") from None
        if len(zone) > _MAX_ZONE_CHARS or not _ZONE.fullmatch(zone):
            raise OrderError(
                f"the zone must look like an IANA name such as Europe/Berlin, "
                f"not {escape_for_display(zone)[:80]!r}"
            )
        return cls(uuid7(), user, name, text, canonical, zone, True, clock.now())


def _plain_name(name: str) -> bool:
    return 1 <= len(name) <= MAX_NAME_CHARS and name == name.strip() and name.isprintable()


class RunOutcome(Enum):
    """How one scheduled time ended."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    MISSED = "missed"


@dataclass(frozen=True, slots=True)
class OrderState:
    """What happened on an order's last runs."""

    last_scheduled: Timestamp | None
    last_outcome: RunOutcome | None
    failures: int  # failed runs since the last success; other outcomes leave it alone
    resumed_at: Timestamp | None = None  # when the user last resumed the order


class OrderStore(Protocol):
    """Where a user's standing orders and their run state are kept."""

    def add(self, order: StandingOrder) -> None:
        """Stores a new order, or raises `OrderStoreError` (for example a name already used)."""
        ...

    def list(self, user: UserId) -> list[StandingOrder]:
        """That user's orders, oldest first."""
        ...

    def find(self, user: UserId, name: str) -> StandingOrder | None:
        """That user's order called `name`, if there is one."""
        ...

    def set_enabled(
        self, user: UserId, name: str, enabled: bool, at: Timestamp | None = None
    ) -> None:
        """Pauses or resumes an order; resuming clears its failures in a row and keeps `at`."""
        ...

    def delete(self, user: UserId, name: str) -> None:
        """Removes an order from the schedule. Its past tasks and audit records stay."""
        ...

    def state(self, order_id: UUID) -> OrderState:
        """The order's run state, or raises `OrderStoreError` for an unknown order."""
        ...

    def record_run(
        self, order_id: UUID, scheduled: Timestamp, outcome: RunOutcome, tokens: int, at: Timestamp
    ) -> None:
        """Records a handled scheduled time, its outcome and the tokens the run used."""
        ...

    def tokens_since(self, user: UserId, since: Timestamp) -> int:
        """Tokens used by that user's order runs recorded at or after `since`."""
        ...
