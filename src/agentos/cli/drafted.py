"""Which skills the agent drafted during a task, found in its audit records."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.audit import AuditEvent


def drafted_names(events: Sequence[AuditEvent]) -> list[str]:
    """The names of the drafts `propose_skill` saved in this task, once each, in order."""
    names: list[str] = []
    asked: str | None = None
    for event in events:
        if event.detail.get("tool") != "propose_skill":
            continue
        if event.kind == "tool_called":
            args = event.detail.get("args")
            name = args.get("name") if isinstance(args, dict) else None
            asked = name if isinstance(name, str) else None
        elif event.kind == "tool_returned":
            if asked is not None and event.outcome == "ok" and asked not in names:
                names.append(asked)
            asked = None
    return names
