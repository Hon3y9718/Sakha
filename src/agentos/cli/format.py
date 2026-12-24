"""Plain-text lines for tasks and audit events, safe to print on a terminal."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime

from agentos.core.audit import AuditEvent
from agentos.core.escape import escape_for_display
from agentos.core.task import Cancelled, Failed, FromOrder, Running, Succeeded, Task, UserCommand
from agentos.core.time import Timestamp
from agentos.store.logs import LogRow

REQUEST_CHARS = 60
DETAIL_CHARS = 200
_ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"


def clock_text(at: Timestamp) -> str:
    """A moment as `2026-12-22 14:03:11` in UTC."""
    return datetime.fromtimestamp(at.millis // 1000, UTC).strftime("%Y-%m-%d %H:%M:%S")


def _short(text: str, limit: int) -> str:
    shown = escape_for_display(text[:limit])
    return shown + _ELLIPSIS if len(text) > limit else shown


def _status_word(task: Task) -> str:
    match task.status:
        case Running():
            return "running"
        case Succeeded():
            return "succeeded"
        case Failed():
            return "failed"
        case Cancelled():
            return "cancelled"


def _origin_words(task: Task) -> str:
    match task.origin:
        case FromOrder(_, name):
            return f"order {escape_for_display(name)}  "
        case UserCommand():
            return ""


def task_lines(tasks: Sequence[Task]) -> list[str]:
    """One line per task: id, time, status and the start of the request."""
    if not tasks:
        return ["no tasks yet"]
    return [
        f"{task.id}  {clock_text(task.created_at)}  {_status_word(task)}  "
        f"{_origin_words(task)}{_short(task.input, REQUEST_CHARS)}"
        for task in tasks
    ]


def audit_lines(events: Sequence[AuditEvent]) -> list[str]:
    """One line per event: time, actor, kind, outcome and a short detail."""
    lines: list[str] = []
    for event in events:
        line = (
            f"{clock_text(event.at)}  {event.actor.kind}:{escape_for_display(event.actor.name)}  "
            f"{event.kind}  {event.outcome}"
        )
        if event.detail:
            detail = json.dumps(
                event.detail, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            )
            line += "  " + _short(detail, DETAIL_CHARS)
        lines.append(line)
    return lines


def log_lines(rows: Sequence[LogRow]) -> list[str]:
    """One line per log record: time, level, event, task, agent, step and the fields."""
    if not rows:
        return ["no log records"]
    lines: list[str] = []
    for row in rows:
        detail = (
            json.dumps(row.fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if row.fields
            else row.message
        )
        lines.append(
            f"{clock_text(row.at)}  {row.level:<7}  {escape_for_display(row.event)}  "
            f"{escape_for_display(row.task or '-')}  {escape_for_display(row.agent or '-')}  "
            f"{'-' if row.step is None else row.step}  {_short(detail, DETAIL_CHARS)}"
        )
    return lines
