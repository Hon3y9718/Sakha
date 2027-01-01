"""The chat tools for AgentOS's own jobs, wired to the functions the commands run."""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from agentos.cli.devices import (
    devices_list,
    devices_revoke,
    make_pairing_code,
    pairing_validity,
)
from agentos.cli.errors import StartupError
from agentos.cli.format import log_lines
from agentos.cli.home import DATABASE_NAME
from agentos.cli.runtime import OwnTools
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.serve import serve_background, server_status, stop_server
from agentos.cli.settingsvc import SettingsError, SettingsService
from agentos.cli.startup import Env
from agentos.cli.wizards import SANDBOX_STEP, doctor_lines
from agentos.core.approval import ApprovalDecision
from agentos.core.audit import Actor, AuditLog
from agentos.core.config import ConfigError
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display
from agentos.core.secrets import Redactor
from agentos.core.time import Clock
from agentos.core.tools import Tool, ToolError
from agentos.store.logs import LogStoreError, SqliteLogHandler
from agentos.tools.agentos import (
    AgentosConfigTool,
    AgentosDevicesTool,
    AgentosDoctorTool,
    AgentosLogsTool,
    AgentosPairTool,
    AgentosServerTool,
)

_READER = Actor("user", "chat")


def _ran(env: Env, command: Callable[[Env], int]) -> str:
    """What the command prints; a failing command becomes a tool error with its words."""
    lines: list[str] = []
    code = command(replace(env, out=lines.append, err=lines.append))
    text = "\n".join(lines)
    if code != 0:
        raise ToolError(text or "the command failed")
    return text


def _status(env: Env) -> str:
    lines: list[str] = []
    server_status(
        replace(env, out=lines.append, err=lines.append)
    )  # exit 1 only means "not running"
    text = "\n".join(lines)
    if text == "not running":
        return (
            "not running. Start it with agentos serve; I can start it for you, and you will be "
            "asked first."
        )
    return text


def _start(env: Env) -> str:
    try:
        return _ran(env, lambda inner: serve_background(inner, os.getuid()))
    except (StartupError, ConfigError) as error:
        raise ToolError(f"the server did not start: {error}") from None


def _doctor(env: Env) -> str:
    # The chat's own shell already started, so the sandbox check is left out, as in the chat.
    return "\n".join(doctor_lines(env, frozenset({SANDBOX_STEP}))) or "no problems found"


def _logs(home: Path, limit: int) -> str:
    try:
        handler = SqliteLogHandler(home / DATABASE_NAME, Redactor([]))
    except LogStoreError as error:
        raise ToolError(str(error)) from None
    with closing(handler):
        return "\n".join(log_lines(handler.recent(None, None, limit)))


def _pair(env: Env, clock: Clock, actor: Actor, name: str, kind: DeviceKind) -> tuple[str, ...]:
    """Makes the code; the lines go back to be shown to the user alone, never to the model."""
    code = make_pairing_code(env, name, kind, clock, actor)
    return (f"pairing code for {escape_for_display(name)}: {code}", pairing_validity())


def _settings_text(service: SettingsService, name: str | None) -> str:
    view = service.read(_READER)
    lines = [f"{s.name} = {s.value}" for s in view.settings if s.tier != "secret"]
    if name is not None:
        lines = [line for line in lines if line.split(" = ", 1)[0] == name]
        if not lines:
            raise ToolError("there is no such setting")
    else:
        lines += [f"key {p}: {'set' if has else 'not set'}" for p, has in view.keys.items()]
    return "\n".join(lines)


def _current(service: SettingsService, name: str) -> str:
    return next(s.value for s in service.read(_READER).settings if s.name == name)


def _changed(service: SettingsService, actor: Actor, name: str, value: str) -> str:
    old = _current(service, name)
    try:
        now = service.set(actor, name, value)
    except SettingsError as error:
        raise ToolError(str(error)) from None
    when = "applies to the next task" if now else "applies after the server restarts"
    return f"changed {name} from {old} ({when})"


def _widening_text(service: SettingsService, name: str, value: str) -> str:
    try:
        return service.request_widening(_READER, name, value).text
    except SettingsError as error:
        raise ToolError(str(error)) from None


def _widened(
    service: SettingsService, actor: Actor, name: str, value: str, decision: ApprovalDecision
) -> str:
    try:
        change = service.request_widening(actor, name, value)
        service.apply_widening(change, decision)
    except SettingsError as error:
        raise ToolError(str(error)) from None
    return f"done: {change.text}"


def own_tools(env: Env, home: Path, store: LayeredSecretStore) -> OwnTools:
    """Makes the tools once the runtime's audit log and clock exist."""

    def make(audit: AuditLog, clock: Clock) -> tuple[Tool, ...]:
        service = SettingsService(home, audit, store, clock)
        return (
            AgentosServerTool(
                lambda: _status(env),
                lambda: _start(env),
                lambda actor: _ran(env, lambda e: stop_server(e, actor)),
            ),
            AgentosDevicesTool(
                lambda: _ran(env, devices_list),
                lambda actor, name: _ran(env, lambda e: devices_revoke(e, name, actor)),
            ),
            AgentosPairTool(lambda actor, name, kind: _pair(env, clock, actor, name, kind)),
            AgentosConfigTool(
                lambda name: _settings_text(service, name),
                lambda name: _current(service, name),
                lambda actor, name, value: _changed(service, actor, name, value),
                lambda name, value: _widening_text(service, name, value),
                lambda actor, name, value, decision: _widened(
                    service, actor, name, value, decision
                ),
            ),
            AgentosDoctorTool(lambda: _doctor(env)),
            AgentosLogsTool(lambda limit: _logs(home, limit)),
        )

    return make
