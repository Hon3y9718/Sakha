"""Which network addresses the user allowed during a task, and which to offer to keep."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.audit import AuditEvent
from agentos.core.time import Timestamp
from agentos.tools.shell import address_note


def approved_domains(events: Sequence[AuditEvent]) -> list[tuple[str, int | None]]:
    """The `(host, port)` pairs the user approved in this task's audit records, once each."""
    approved: list[tuple[str, int | None]] = []
    asked: tuple[str, int | None] | None = None
    for event in events:
        if event.kind == "approval_requested":
            host, port = event.detail.get("host"), event.detail.get("port")
            asked = (
                (host, port)
                if isinstance(host, str) and (port is None or isinstance(port, int))
                else None
            )
        elif event.kind == "approval_answered":
            if asked is not None and event.outcome == "ok":
                approved.append(asked)
            asked = None
    return list(dict.fromkeys(approved))


def offer_pattern(host: str, port: int | None) -> str | None:
    """What to offer to add to `allowed_domains` for an approved address, or None for none."""
    if address_note(host):
        return None  # an address on the user's own machine or network is never offered
    name = host.lower()
    return name if port is None else f"{name}:{port}"


def approved_connector_hosts(
    events: Sequence[AuditEvent], since: Timestamp
) -> list[tuple[str, str, int | None]]:
    """The `(connector, host, port)` the user allowed a connector since `since`, once each."""
    approved: list[tuple[str, str, int | None]] = []
    for event in events:
        if event.kind != "connector_host_asked" or event.at < since:
            continue
        name, host, port = (event.detail.get(key) for key in ("connector", "host", "port"))
        if (
            event.detail.get("allowed") is True
            and isinstance(name, str)
            and isinstance(host, str)
            and (port is None or isinstance(port, int))
        ):
            approved.append((name, host, port))
    return list(dict.fromkeys(approved))
