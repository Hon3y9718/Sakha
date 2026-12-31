"""`agentos devices` and `agentos monitor`: run on the server's own console, by its user."""

from __future__ import annotations

import uuid
from contextlib import closing

from agentos.cli.format import clock_text
from agentos.cli.home import DATABASE_NAME
from agentos.cli.startup import Env, open_home
from agentos.core.audit import Actor, AuditEvent
from agentos.core.devices import PAIRING_CODE_TTL_MILLIS, DeviceKind
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.time import Clock, SystemClock
from agentos.server.metrics import Observer, monitor_lines
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from agentos.store.logs import SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore

DEVICES_NAME = "devices.db"
CONSOLE = Actor("user", "console")
# What only the running server knows; a separate process cannot report it.
_SERVER_ONLY = ("uptime:", "shell sandbox:", "pending approvals:")


def _record(
    audit: SqliteAuditLog, clock: Clock, kind: str, detail: JsonObject, actor: Actor = CONSOLE
) -> None:
    audit.append(
        AuditEvent(uuid.uuid7(), clock.now(), UserId.local(), None, actor, kind, "ok", detail)
    )


def make_pairing_code(
    env: Env, name: str, kind: DeviceKind, clock: Clock, actor: Actor = CONSOLE
) -> str:
    """Makes a one-time pairing code and records it; the code itself is kept nowhere else."""
    home = open_home(env)
    with (
        closing(SqliteDeviceStore(home / DEVICES_NAME, clock)) as devices,
        closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit,
    ):
        code = devices.create_pairing_code(name, kind)
        _record(audit, clock, "device_pairing_started", {"name": name, "kind": kind.value}, actor)
    return code


def pairing_validity() -> str:
    """The line saying how long a pairing code works."""
    return f"it works once and is valid for {PAIRING_CODE_TTL_MILLIS // 60_000} minutes"


def devices_add(env: Env, name: str, kind: DeviceKind) -> int:
    """Makes a one-time pairing code and prints it; nothing else secret is printed or kept."""
    code = make_pairing_code(env, name, kind, SystemClock())
    env.out(f"pairing code for {name}: {code}")
    env.out(pairing_validity())
    return 0


def devices_list(env: Env) -> int:
    """Prints each device's name, kind, when it paired and when it was last seen."""
    home = open_home(env)
    with closing(SqliteDeviceStore(home / DEVICES_NAME, SystemClock())) as devices:
        found = devices.list_devices()
    if not found:
        env.out("no devices are paired")
    for device in found:
        seen = clock_text(device.last_seen) if device.last_seen else "never"
        env.out(
            f"{escape_for_display(device.name)}  {device.kind.value}  "
            f"paired {clock_text(device.paired_at)}  last seen {seen}"
        )
    return 0


def devices_revoke(env: Env, name: str, actor: Actor = CONSOLE) -> int:
    """Revokes the device at once; its token stops working on its next request."""
    home = open_home(env)
    clock = SystemClock()
    with (
        closing(SqliteDeviceStore(home / DEVICES_NAME, clock)) as devices,
        closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit,
    ):
        if not devices.revoke(name):
            env.err(f"no paired device is named {escape_for_display(name)}")
            return 1
        _record(audit, clock, "device_revoked", {"name": name}, actor)
    env.out(f"revoked {escape_for_display(name)}")
    return 0


def monitor(env: Env) -> int:
    """Prints the server's figures, read from the same stores."""
    path = open_home(env) / DATABASE_NAME
    clock = SystemClock()
    with (
        closing(SqliteTaskStore(path, Redactor([]))) as tasks,
        closing(SqliteLogHandler(path, Redactor([]))) as logs,
    ):
        metrics = Observer(tasks, logs, None, clock, False).collect()
    for line in monitor_lines(metrics):
        if not line.startswith(_SERVER_ONLY):
            env.out(line)
    return 0
