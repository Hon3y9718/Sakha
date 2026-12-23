"""The shell lines the user approved during a task, from which to offer trusted commands."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.audit import AuditEvent


def approved_shell_lines(events: Sequence[AuditEvent]) -> list[str]:
    """Lines the user approved that ran as tier 1 with no saved rule, once each, in order."""
    lines: list[str] = []
    approved = False  # the last question the user was asked was answered yes
    command: str | None = None
    for event in events:
        detail = event.detail
        if event.kind == "approval_answered":
            approved = event.outcome == "ok"
        elif event.kind == "tool_called" and detail.get("tool") == "shell":
            args = detail.get("args")
            text = args.get("command") if isinstance(args, dict) else None
            command = text if approved and isinstance(text, str) else None
            approved = False
        elif event.kind == "tool_returned" and detail.get("tool") == "shell":
            if command is not None and detail.get("tier") == "1" and "rule" not in detail:
                lines.append(command)
            command = None
    return list(dict.fromkeys(lines))
