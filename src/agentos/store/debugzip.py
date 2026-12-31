"""The debug zip of some tasks, built from the stores. The CLI and the server both use it."""

from __future__ import annotations

import io
import json
import platform
import tomllib
import zipfile
from collections.abc import Sequence
from datetime import datetime
from importlib.metadata import version
from typing import Protocol, cast

from agentos.core.audit import AuditLog
from agentos.core.debug import (
    DebugLevel,
    LogLine,
    TaskTrace,
    events_jsonl,
    redacted_config,
    timeline_markdown,
)
from agentos.core.ids import TaskId
from agentos.core.secrets import Redactor
from agentos.core.task import Task
from agentos.store.logs import LogRow

MAX_LOG_LINES = 10_000
_README = """This zip explains how and why each step of the chosen tasks happened.
{origin}

timeline.md           the tasks step by step in plain words: each gate decision names its rule
                      and reason; read it first
events.jsonl          the raw audit events and log lines, one JSON object per line
config.redacted.toml  your config with every secret value removed
environment.json      the AgentOS and Python versions, the platform, and the names of the
                      connectors and folders that are on (never environment values)

Level: {level}. {level_text}
Secrets are removed from every file. Check the files before you share them.
"""
CLI_ORIGIN = "It was made by `agentos debug export` on your own machine and was not sent anywhere."
SERVER_ORIGIN = (
    "It was made by your AgentOS server for a paired device that asked for it, "
    "and was sent only to that device."
)
_LEVEL_TEXT = {
    DebugLevel.SUMMARY: "Requests, tool arguments, tool output and replies show only their size "
    "and a short hash.",
    DebugLevel.FULL: "Requests, tool arguments, tool output and replies are included in full, "
    "so the files may hold private content.",
}


class LogReader(Protocol):
    """Where a task's log lines are read from."""

    def recent(self, task: TaskId | None, level: str | None, limit: int) -> list[LogRow]:
        """The newest `limit` rows of that task."""
        ...


def _environment(config_text: str | None) -> str:
    """Versions, platform and the names of what is on; never an environment value."""
    try:
        data = {} if config_text is None else tomllib.loads(config_text)
    except tomllib.TOMLDecodeError:
        data = {}
    files = cast("dict[str, object]", data.get("files", {}))
    connectors = cast("dict[str, object]", data.get("connectors", {}))
    allowed = files.get("allowed", [])
    summary = {
        "agentos_version": version("agentos"),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "connectors": sorted(connectors),
        "folders": allowed,
    }
    return json.dumps(summary, indent=2) + "\n"


def _trace(task: Task, audit: AuditLog, logs: LogReader | None) -> TaskTrace:
    rows = logs.recent(task.id, None, MAX_LOG_LINES) if logs else []
    lines = [
        LogLine(r.at, r.level, r.logger, r.event, r.task, r.step, r.message, r.fields) for r in rows
    ]
    return TaskTrace(task.id, audit.for_task(task.id), lines)


def _zip(files: dict[str, str], moment: datetime) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            info = zipfile.ZipInfo(name, moment.timetuple()[:6])
            archive.writestr(info, text, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def debug_zip(
    tasks: Sequence[Task],
    audit: AuditLog,
    logs: LogReader | None,
    level: DebugLevel,
    redactor: Redactor,
    config_text: str | None,
    moment: datetime,
    origin: str,
) -> bytes:
    """The five files for `tasks`, zipped; `redactor` hides every secret in each of them."""
    traces = [_trace(task, audit, logs) for task in tasks]
    return _zip(
        {
            "timeline.md": timeline_markdown(traces, level, redactor),
            "events.jsonl": events_jsonl(traces, level, redactor),
            "config.redacted.toml": redacted_config(config_text or "", redactor),
            "environment.json": redactor.redact(_environment(config_text)),
            "README.txt": _README.format(
                origin=origin, level=level.value, level_text=_LEVEL_TEXT[level]
            ),
        },
        moment,
    )
