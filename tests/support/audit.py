"""An in-memory audit log for tests of the agent loop."""

from agentos.core.audit import AuditError, AuditEvent
from agentos.core.ids import TaskId


class ListAuditLog:
    """An `AuditLog` that keeps events in a list. `fail_on` makes one event kind unwritable."""

    def __init__(self, fail_on: str | None = None) -> None:
        self.events: list[AuditEvent] = []
        self._fail_on = fail_on

    def append(self, event: AuditEvent) -> None:
        if event.kind == self._fail_on:
            raise AuditError("the scripted audit log cannot write this event")
        self.events.append(event)

    def for_task(self, task: TaskId) -> list[AuditEvent]:
        return [e for e in self.events if e.task == task]

    def without_task(self) -> list[AuditEvent]:
        return [e for e in self.events if e.task is None]
