"""`/connectors` in the chat: the list, the review of waiting tools and the kill switch.

Only the user's own typed command reaches this. Nothing the model, a server or a caller says can
confirm a tool or stop a server from here.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable, Sequence

from textual.app import App

from agentos.cli.connectors import ACTOR
from agentos.cli.grantscreen import GrantScreen
from agentos.cli.orders import OrdersUsageError, split_words
from agentos.cli.runtime import Runtime
from agentos.core.audit import AuditError, AuditEvent
from agentos.core.config import Config
from agentos.core.connectors import OfferedTool, ReviewEntry, ReviewStatus
from agentos.core.escape import escape_for_display
from agentos.store.connectors import ConnectorStoreError
from agentos.tools.mcpservers import ServerStatus

USAGE = "usage: /connectors [review NAME | stop]"
NONE = "connectors: none"
YES = "yes"
FINGERPRINT_SHOWN = 12


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'s' * (number != 1)}"


def status_line(config: Config, statuses: Sequence[ServerStatus]) -> str:
    """The connectors line of `/status`: counts of on, running and tools waiting for review."""
    if not config.connectors.mcp:
        return NONE
    on = sum(server.enabled for server in config.connectors.mcp.values())
    running = sum(status.running for status in statuses)
    waiting = sum(len(status.waiting) for status in statuses)
    return f"connectors: {on} on, {running} running, {_count(waiting, 'tool')} waiting for review"


def connector_lines(
    config: Config, statuses: Sequence[ServerStatus], deleted: Sequence[str]
) -> list[str]:
    """One line per connector from the config and what is running; no network is touched."""
    servers = config.connectors.mcp
    if not servers:
        return [NONE]
    by_name = {status.name: status for status in statuses}
    lines: list[str] = []
    for name, server in servers.items():
        status = by_name.get(name)
        hosts = [server.url.split("/")[2]] if server.url else []
        hosts = ", ".join(map(escape_for_display, dict.fromkeys([*hosts, *server.hosts]))) or "none"
        trusted = ", ".join(map(escape_for_display, server.trusted_tools)) or "none"
        offered = status.offered if status else ()
        waiting = len(status.waiting) if status else 0
        state = "running" if status and status.running else "not running"
        lines.append(
            f"{name}  {'command' if server.command is not None else 'url'}  "
            f"{'on' if server.enabled else 'off'}  {state}  "
            f"{_count(len(offered), 'tool')} offered, {waiting} waiting  "
            f"hosts: {hosts}  trusted tools: {trusted}"
        )
        if offered:
            lines.append(f"  offered: {', '.join(map(escape_for_display, offered))}")
        if status and status.problem:
            lines.append(f"  not running: {escape_for_display(status.problem)}")
    if deleted:
        lines.append("left out because they delete: " + ", ".join(map(escape_for_display, deleted)))
    return lines


def _short(fingerprint: str) -> str:
    return fingerprint[:FINGERPRINT_SHOWN]


def review_question(name: str, tool: OfferedTool, entry: ReviewEntry) -> str:
    """What the user sees before confirming one tool; the server's claims are labelled."""
    lines = [f"connector {name}, tool {tool.name}: {entry.status.value}", ""]
    lines.append(f"description: {tool.description or '(none)'}")
    claims = json.dumps(tool.annotations, sort_keys=True) if tool.annotations else "(nothing)"
    lines.append(f"the server says: {claims}")
    if entry.status is ReviewStatus.CHANGED and entry.old_fingerprint is not None:
        lines.append(
            f"changed since you confirmed it: before {_short(entry.old_fingerprint)}, "
            f"after {_short(entry.fingerprint)} (the text it had before is not kept)"
        )
    lines.append("Its text and results go to your model provider. Offer this tool to the agent?")
    return "\n".join(lines)


async def chat_connectors(
    app: App[None],
    arguments: str,
    runtime: Runtime,
    config: Config,
    notice: Callable[[str], Awaitable[None]],
) -> None:
    """`/connectors`, `/connectors review NAME` and `/connectors stop`."""
    try:
        words = split_words(arguments)
    except OrdersUsageError:
        words = ["?"]
    servers = runtime.servers
    match words:
        case []:
            statuses = servers.status() if servers else ()
            deleted = servers.deleted_tools() if servers else ()
            await notice("\n".join(connector_lines(config, statuses, deleted)))
        case ["stop"]:
            await _stop(runtime, notice)
        case ["review", name]:
            await _review(app, runtime, name, notice)
        case _:
            await notice(USAGE)


async def _stop(runtime: Runtime, notice: Callable[[str], Awaitable[None]]) -> None:
    if runtime.servers is None:
        await notice(f"{NONE} (nothing to stop)")
        return
    try:
        runtime.audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=runtime.clock.now(),
                user=runtime.user,
                task=None,
                actor=ACTOR,
                kind="connector_stop_requested",
                outcome="ok",
                detail={},
            )
        )
    except AuditError as error:
        await notice(f"nothing was stopped: the audit log cannot be written ({error})")
        return
    await runtime.kill_connectors()
    await notice(
        "Every connector is stopped, calls in progress failed, and their tools are gone "
        "until the next start. Turn them off for good with `agentos connectors off --all`."
    )


async def _review(
    app: App[None], runtime: Runtime, name: str, notice: Callable[[str], Awaitable[None]]
) -> None:
    status = (
        next((s for s in runtime.servers.status() if s.name == name), None)
        if (runtime.servers)
        else None
    )
    shown = escape_for_display(name)
    if status is None or runtime.connector_store is None:
        await notice(f"no connector called {shown} is running, so there is nothing to review")
        return
    if not status.waiting_tools:
        await notice(f"{shown} has no tool waiting for review")
        return
    entries = {entry.tool: entry for entry in status.waiting}
    confirmed: list[str] = []
    for tool in status.waiting_tools:
        entry = entries[tool.name]
        answer = await app.push_screen(
            GrantScreen(
                f"Review a tool of {name}",
                review_question(name, tool, entry),
                [(YES, "Yes, offer this tool"), ("no", "No, keep it off (esc)")],
            ),
            wait_for_dismiss=True,
        )
        if answer != YES:
            continue
        try:
            runtime.connector_store.confirm(name, tool.name, entry.fingerprint)
        except (ConnectorStoreError, AuditError) as error:
            await notice(f"{escape_for_display(tool.name)} was not confirmed: {error}")
            continue
        confirmed.append(tool.name)
    notices = await runtime.refresh_connector(name) if confirmed else []
    done = ", ".join(map(escape_for_display, confirmed)) or "none"
    await notice("\n".join([f"confirmed: {done}", *notices]))
