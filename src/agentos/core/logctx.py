"""Whose log record it is: the task, user, agent and step that are running."""

from __future__ import annotations

import logging
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace

from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonValue


@dataclass(frozen=True, slots=True)
class LogContext:
    """What is running right now. `step` is None between steps."""

    task_id: str
    user: str
    agent: str
    step: int | None = None


_current: ContextVar[LogContext | None] = ContextVar("log_context", default=None)


def bind_task(task: TaskId, user: UserId, agent: str) -> Token[LogContext | None]:
    """Marks everything that logs from here on as part of this task; undo with `unbind`."""
    return _current.set(LogContext(str(task), user.value, agent))


def bind_step(step: int) -> None:
    """Marks what is logged from here on as part of this step of the bound task."""
    if (context := _current.get()) is not None:
        _current.set(replace(context, step=step))


def unbind(token: Token[LogContext | None]) -> None:
    """Goes back to what was bound before `bind_task`."""
    _current.reset(token)


class ContextFilter(logging.Filter):
    """Adds `task_id`, `user`, `agent` and `step` to every record (None when nothing is bound)."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = _current.get()
        record.task_id = context.task_id if context else None
        record.user = context.user if context else None
        record.agent = context.agent if context else None
        record.step = context.step if context else None
        return True


def log_event(
    logger: logging.Logger, event: str, level: int = logging.INFO, **fields: JsonValue
) -> None:
    """Logs one named event with its fields, for a handler that stores records as rows."""
    logger.log(level, event, extra={"event": event, "data": fields})
