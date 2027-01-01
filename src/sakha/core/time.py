"""Wall-clock time for recorded timestamps. Durations use `time.monotonic()` instead."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, order=True, slots=True)
class Timestamp:
    """Milliseconds since the unix epoch."""

    millis: int


class Clock(Protocol):
    """Source of wall-clock time for recorded times."""

    def now(self) -> Timestamp:
        """The current time."""
        ...


class SystemClock:
    """The operating system clock."""

    def now(self) -> Timestamp:
        return Timestamp(time.time_ns() // 1_000_000)
