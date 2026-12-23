"""A reporter for tests that remembers every event, and the state of the audit log at each."""

from agentos.core.reporter import AgentEvent
from tests.support.audit import ListAuditLog


class RecordingReporter:
    """Keeps events in order; with an audit log, also the last record written when each came."""

    def __init__(self, audit: ListAuditLog | None = None, fail: Exception | None = None) -> None:
        self.events: list[AgentEvent] = []
        self.last_audit_kind: list[str | None] = []
        self._audit = audit
        self._fail = fail

    def report(self, event: AgentEvent) -> None:
        self.events.append(event)
        if self._audit is not None:
            log = self._audit.events
            self.last_audit_kind.append(log[-1].kind if log else None)
        if self._fail is not None:
            raise self._fail

    def kinds(self) -> list[str]:
        return [type(event).__name__ for event in self.events]
