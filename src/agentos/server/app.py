"""The HTTP app. It takes everything it uses as arguments and opens nothing itself."""

from __future__ import annotations

import asyncio

from starlette.applications import Starlette
from starlette.middleware import Middleware

from agentos.core.approval import Approver
from agentos.core.audit import AuditLog
from agentos.core.devices import FailureLimiter
from agentos.core.ids import UserId
from agentos.core.pending import PendingApprovals
from agentos.core.secrets import Redactor
from agentos.core.time import Clock
from agentos.server.approvals import ServerApprover, approval_routes
from agentos.server.auth import ApiAudit, Authenticator, Sleep
from agentos.server.events import MAX_EVENTS, QUEUE_SIZE, EventHub, event_routes
from agentos.server.metrics import LogStats, Observer, TaskStats, metrics_routes
from agentos.server.tasks import TaskRunner, task_routes
from agentos.store.devices import SqliteDeviceStore
from agentos.web.app import web_routes
from agentos.web.approvals import WebApprovals
from agentos.web.guard import Guard, WebSettings
from agentos.web.pages import StatusInfo, page_routes
from agentos.web.session import Sessions

DEFAULT_MAX_BODY_BYTES = 256 * 1024
DEFAULT_APPROVAL_TIMEOUT_SECS = 900


def create_app(
    *,
    devices: SqliteDeviceStore,
    runner: TaskRunner,
    tasks: TaskStats,
    audit: AuditLog,
    user: UserId,
    redactor: Redactor,
    clock: Clock,
    limiter: FailureLimiter,
    max_running_tasks: int,
    approver: Approver | None = None,
    pending: PendingApprovals | None = None,
    approval_timeout_secs: float = DEFAULT_APPROVAL_TIMEOUT_SECS,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    event_buffer: int = MAX_EVENTS,
    event_queue: int = QUEUE_SIZE,
    logs: LogStats | None = None,
    sandbox_works: bool = False,
    sleep: Sleep = asyncio.sleep,
    web: WebSettings | None = None,
    status: StatusInfo = StatusInfo(),  # noqa: B008 - a frozen value
) -> Starlette:
    """The API for paired devices and clients. It listens on nothing; the caller serves it.

    Tasks ask `approver`, which defaults to `pending` (a new list if none is given) with the
    approval wait; devices answer what is on `pending` through the API. With `web` (the listen
    address and port) the web interface is served too and every request is host-checked;
    `status` is what its status page shows besides the figures.
    """
    pending = pending if pending is not None else PendingApprovals(clock)
    approver = approver or ServerApprover(pending, approval_timeout_secs)
    hub = EventHub(clock, event_buffer, queue_size=event_queue)
    auth = Authenticator(devices, limiter, sleep)
    api_audit = ApiAudit(audit, user, clock)
    observer = Observer(tasks, logs, pending, clock, sandbox_works)
    sessions = Sessions(devices, auth, api_audit)
    return Starlette(
        routes=[
            *auth.pairing_routes(api_audit),
            *task_routes(
                auth,
                runner,
                tasks,
                api_audit,
                user,
                approver,
                hub.publish,
                max_running_tasks,
                max_body_bytes,
            ),
            *approval_routes(auth, pending, user, redactor, max_body_bytes),
            *event_routes(auth, hub, devices, sleep),
            *metrics_routes(auth, observer),
            *(
                web_routes(
                    sessions,
                    [
                        *WebApprovals(
                            sessions, pending, user, redactor, approval_timeout_secs
                        ).routes(),
                        *page_routes(
                            sessions, devices, api_audit, observer, status, tasks, logs, user
                        ),
                    ],
                )
                if web
                else []
            ),
        ],
        middleware=[Middleware(Guard, settings=web)] if web else [],
    )
