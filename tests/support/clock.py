"""Test clock that moves only when told to."""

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
