"""Task and user identifiers."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from uuid import UUID

_CANONICAL = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class TaskIdError(ValueError):
    """A string that is not a task id."""

    def __init__(self, text: str) -> None:
        super().__init__(f"not a task id: {text!r}")
        self.input = text


@dataclass(frozen=True, order=True, slots=True)
class TaskId:
    """Identifies a task. A UUID v7, so ids sort by creation time."""

    value: UUID

    @classmethod
    def new(cls) -> TaskId:
        """Creates a new time-ordered id."""
        return cls(uuid.uuid7())

    @classmethod
    def parse(cls, text: str) -> TaskId:
        """Parses the form `str()` prints; raises `TaskIdError` for anything else."""
        # UUID() also takes braced, URN and no-hyphen spellings, so check the shape first.
        if not _CANONICAL.fullmatch(text):
            raise TaskIdError(text)
        parsed = UUID(text)
        if parsed.version != 7:
            raise TaskIdError(text)
        return cls(parsed)

    def __str__(self) -> str:
        return str(self.value)


class UserIdError(ValueError):
    """An invalid user id."""


@dataclass(frozen=True, slots=True)
class UserId:
    """Identifies the user a task or record belongs to. `"local"` in v1."""

    value: str

    def __post_init__(self) -> None:
        if not self.value or self.value != self.value.strip() or not self.value.isprintable():
            raise UserIdError(
                "user id must be printable text without leading or trailing whitespace"
            )

    @classmethod
    def local(cls) -> UserId:
        """The single local user of v1."""
        return cls("local")
