"""`agentos debug export`: one zip that says how and why each step of some tasks happened.

Run by the user, from their own terminal. It only reads the records and the config, makes no
network call, never replaces a file and writes nothing but the zip and one audit event.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from agentos.cli.format import clock_text
from agentos.cli.home import DATABASE_NAME, read_config
from agentos.cli.startup import Env, open_home, secret_store
from agentos.cli.usage import UsageError, number_reason, option_values
from agentos.core.audit import Actor, AuditEvent
from agentos.core.config import ConfigError, default_secret_name, parse_config
from agentos.core.debug import (
    SECRET_NAME,
    DebugLevel,
)
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.models import Provider
from agentos.core.secrets import Redactor, Secret, SecretError
from agentos.core.task import Task
from agentos.core.time import SystemClock, Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.debugzip import CLI_ORIGIN, debug_zip
from agentos.store.logs import SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore

MAX_TASKS = 1000
_MINUTE_MS = 60_000
_UNIT_MS = {"m": _MINUTE_MS, "h": 60 * _MINUTE_MS, "d": 24 * 60 * _MINUTE_MS}
_AGO = re.compile(r"([0-9]{1,6})([mhd])")
_SELECTORS = ("--task", "--last", "--device", "--since")
_ACTOR = Actor("user", "console")
_WARNING = (
    "The full file holds the text of your requests, tool output and replies. It may contain "
    "private content, such as emails and files. Only share it with someone you trust."
)


@dataclass(frozen=True, slots=True)
class _Options:
    selector: str
    value: str
    full: bool
    out: str | None


def _parse(options: Sequence[str]) -> _Options:
    """The options, each at most once with at most one selector; raises `UsageError` if wrong."""
    full = "--full" in options
    rest = [o for o in options if o != "--full"]
    if len(options) - len(rest) > 1:
        raise UsageError("debug", "--full was given twice")
    given = option_values("debug", rest, (*_SELECTORS, "--out"))
    chosen = [name for name in _SELECTORS if name in given]
    if len(chosen) > 1:
        raise UsageError("debug", f"use only one of {', '.join(_SELECTORS)}")
    selector, value = (chosen[0], given[chosen[0]]) if chosen else ("--last", "1")
    if selector == "--last" and not (
        value.isascii() and value.isdecimal() and 0 < int(value) <= MAX_TASKS
    ):
        raise UsageError("debug", number_reason("--last", MAX_TASKS))
    if selector == "--since" and _since(value, 0) is None:
        raise UsageError(
            "debug", f"bad value for --since: {value} (like 30m, 2h, 7d or 2026-01-31)"
        )
    return _Options(selector, value, full, given.get("--out"))


def _since(text: str, now_ms: int) -> int | None:
    """The moment `text` names, in milliseconds since the epoch; None if it is not a time."""
    if ago := _AGO.fullmatch(text):
        return now_ms - int(ago[1]) * _UNIT_MS[ago[2]]
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return int(moment.replace(tzinfo=moment.tzinfo or UTC).timestamp() * 1000)


def _select(tasks: SqliteTaskStore, options: _Options, now: Timestamp) -> list[Task]:
    """The chosen tasks, oldest first."""
    user = UserId.local()
    match options.selector:
        case "--task":
            try:
                found = tasks.get(user, TaskId.parse(options.value))
            except TaskIdError:
                found = None
            chosen = [] if found is None else [found]
        case "--last":
            chosen = tasks.recent(user, int(options.value))
        case "--device":
            chosen = [
                t
                for t in tasks.recent(user, MAX_TASKS)
                if t.origin.sender and t.origin.sender.name == options.value
            ]
        case _:
            since = _since(options.value, now.millis) or 0
            chosen = [t for t in tasks.recent(user, MAX_TASKS) if t.created_at.millis >= since]
    return chosen[::-1]


def _secret(value: str) -> Secret | None:
    try:
        return Secret(value)
    except SecretError:
        return None


def _redactor(env: Env, config_text: str | None) -> Redactor:
    """Hides every key the model providers use and every environment value that looks secret."""
    try:
        config = None if config_text is None else parse_config(config_text)
    except ConfigError:
        config = None
    store = secret_store(env, config)
    found: list[Secret | None] = [
        _secret(value) for name, value in env.environ.items() if SECRET_NAME.search(name)
    ]
    for provider in Provider:
        name = (config.secrets.get(provider) if config else None) or default_secret_name(provider)
        try:
            found.append(store.get(name))
        except SecretError:
            continue
    return Redactor([secret for secret in found if secret])


def _confirmed(env: Env) -> bool:
    env.err(_WARNING)
    return env.ask("Type yes to include the text: ").strip().lower() == "yes"


def _write_new(path: Path, data: bytes) -> None:
    """Creates the file private to its owner; never replaces or follows an existing file."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def debug_export(env: Env, options: Sequence[str]) -> int:
    """Writes the debug zip; returns the exit code (2 for a wrong command, 1 for no export)."""
    parsed = _parse(options)
    if parsed.full and not env.interactive:
        env.err("--full needs a terminal to confirm on, and there is none: nothing was written")
        return 2
    home = open_home(env)
    path, clock = home / DATABASE_NAME, SystemClock()
    if not path.exists():
        env.err("no matching task")
        return 1
    with (
        closing(SqliteTaskStore(path, Redactor([]))) as tasks,
        closing(SqliteAuditLog(path, Redactor([]))) as audit,
        closing(SqliteLogHandler(path, Redactor([]))) as logs,
    ):
        chosen = _select(tasks, parsed, clock.now())
        if not chosen:
            env.err("no matching task")
            return 1
        if parsed.full and not _confirmed(env):
            env.err("nothing was written")
            return 1
        level = DebugLevel.FULL if parsed.full else DebugLevel.SUMMARY
        config_text = read_config(home)
        redactor = _redactor(env, config_text)
        moment = datetime.fromtimestamp(clock.now().millis / 1000, UTC)
        body = debug_zip(chosen, audit, logs, level, redactor, config_text, moment, CLI_ORIGIN)
        out = env.cwd / (parsed.out or f"agentos-debug-{moment:%Y%m%d-%H%M%S}.zip")
        try:
            _write_new(out, body)
        except FileExistsError:
            env.err(f"{escape_for_display(str(out))} already exists and was not changed")
            return 1
        except OSError as error:
            env.err(f"cannot write {escape_for_display(str(out))}: {error.strerror}")
            return 1
        try:
            audit.append(
                AuditEvent(
                    uuid.uuid7(),
                    clock.now(),
                    UserId.local(),
                    None,
                    _ACTOR,
                    "debug_exported",
                    "ok",
                    {
                        "tasks": [str(t.id) for t in chosen],
                        "level": level.value,
                        "file": out.name,
                    },
                )
            )
        except BaseException:
            out.unlink()  # an export with no audit event must not stay behind
            raise
    env.out(
        f"wrote {escape_for_display(str(out))} ({len(chosen)} tasks, {level.value}, "
        f"up to {clock_text(clock.now())} UTC)"
    )
    return 0
