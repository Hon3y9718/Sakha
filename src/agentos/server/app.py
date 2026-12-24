"""The HTTP app. It takes everything it uses as arguments and opens nothing itself."""

from __future__ import annotations

import asyncio

from starlette.applications import Starlette

from agentos.core.approval import Approver
from agentos.core.audit import AuditLog
from agentos.core.devices import FailureLimiter
from agentos.core.ids import UserId
from agentos.core.time import Clock
from agentos.server.auth import ApiAudit, Authenticator, Sleep
from agentos.server.metrics import LogStats, PendingList, TaskStats, metrics_routes
from agentos.server.tasks import TaskRunner, task_routes
from agentos.store.devices import SqliteDeviceStore

DEFAULT_MAX_BODY_BYTES = 256 * 1024


def create_app(
    *,
    devices: SqliteDeviceStore,
    runner: TaskRunner,
    tasks: TaskStats,
    audit: AuditLog,
    user: UserId,
    approver: Approver,
    clock: Clock,
    limiter: FailureLimiter,
    max_running_tasks: int,
    pending: PendingList | None = None,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    logs: LogStats | None = None,
    sandbox_works: bool = False,
    sleep: Sleep = asyncio.sleep,
) -> Starlette:
    """The API for paired devices and clients. It listens on nothing; the caller serves it."""
    auth = Authenticator(devices, limiter, sleep)
    api_audit = ApiAudit(audit, user, clock)
    return Starlette(
        routes=[
            *auth.pairing_routes(api_audit),
            *task_routes(
                auth, runner, tasks, api_audit, user, approver, max_running_tasks, max_body_bytes
            ),
            *metrics_routes(auth, tasks, logs, pending, clock, sandbox_works),
        ]
    )
