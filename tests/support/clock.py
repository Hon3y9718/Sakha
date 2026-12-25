"""Test clock that moves only when told to."""

import asyncio

from agentos.core.time import Timestamp


class FixedClock:
    """A `Clock` for tests."""

    def __init__(self, at: Timestamp) -> None:
        self._millis = at.millis

    def now(self) -> Timestamp:
        return Timestamp(self._millis)

    def set(self, at: Timestamp) -> None:
        """Sets the time, forwards or backwards."""
        self._millis = at.millis

    def advance(self, millis: int) -> None:
        """Moves the time forward."""
        self._millis += millis


class FakeSleep:
    """A `sleep` that never waits: it moves a clock forward and records the request.

    After `limit` calls it waits for ever, so a loop under test stops where the test wants.
    """

    def __init__(self, clock: FixedClock, limit: int | None = None) -> None:
        self._clock = clock
        self._limit = limit
        self.requested: list[float] = []

    async def __call__(self, seconds: float) -> None:
        if self._limit is not None and len(self.requested) >= self._limit:
            await asyncio.Event().wait()
        self.requested.append(seconds)
        self._clock.advance(round(seconds * 1000))
        await asyncio.sleep(0)
