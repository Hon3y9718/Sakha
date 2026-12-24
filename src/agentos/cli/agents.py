"""The agents panel's logic: each agent's state and transcript, taken only from agent events."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from agentos.core.escape import escape_for_display
from agentos.core.reporter import (
    AgentEvent,
    ApprovalAnswered,
    ApprovalAsked,
    TaskFinished,
    TaskStarted,
)
from agentos.core.task import Failed, Succeeded

MAIN = "main"


class AgentState(Enum):
    """What an agent is doing, as the panel shows it."""

    IDLE = "idle"
    RUNNING = "running"
    WAITING = "waiting for you"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class AgentRow:
    """One panel row: the name escaped for display, and the state."""

    name: str
    state: AgentState


class Agents:
    """Feed it every event; it keeps each agent's state and its events in order."""

    def __init__(self) -> None:
        self._states: dict[str, AgentState] = {MAIN: AgentState.IDLE}
        self._events: dict[str, list[AgentEvent]] = {}

    def report(self, event: AgentEvent) -> None:
        """Takes one event: routes it to its agent and updates that agent's state."""
        self._events.setdefault(event.agent, []).append(event)
        state = self._states.get(event.agent, AgentState.IDLE)
        match event:
            case TaskStarted() | ApprovalAnswered():
                state = AgentState.RUNNING
            case ApprovalAsked():
                state = AgentState.WAITING
            case TaskFinished(status=Succeeded()):
                state = AgentState.DONE
            case TaskFinished(status=Failed()):
                state = AgentState.FAILED
            case TaskFinished():  # cancelled: nothing is running, nothing to report
                state = AgentState.IDLE
            case _:
                pass
        self._states[event.agent] = state

    def rows(self) -> tuple[AgentRow, ...]:
        """Every agent, main first, then in the order they first appeared."""
        return tuple(AgentRow(escape_for_display(n), s) for n, s in self._states.items())

    def events(self, agent: str) -> tuple[AgentEvent, ...]:
        """The events of `agent` (its raw name), in arrival order."""
        return tuple(self._events.get(agent, ()))

    def hint(self) -> str:
        """`N agents running \u00b7 M need you`, or an empty text when nothing is running."""
        waiting = sum(s is AgentState.WAITING for s in self._states.values())
        running = waiting + sum(s is AgentState.RUNNING for s in self._states.values())
        if running == 0:
            return ""
        noun = "agent" if running == 1 else "agents"
        return f"{running} {noun} running \u00b7 {waiting} need you"
