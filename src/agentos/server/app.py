"""The HTTP app. It takes everything it uses as arguments and opens nothing itself."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from starlette.applications import Starlette
from starlette.middleware import Middleware

from agentos.cli.settingsvc import SettingsService
from agentos.core.approval import Approver
from agentos.core.audit import AuditLog
from agentos.core.devices import FailureLimiter
from agentos.core.ids import UserId
from agentos.core.pending import PendingApprovals
from agentos.core.pricing import SpendMeter
from agentos.core.secrets import Redactor
from agentos.core.time import Clock
from agentos.server.approvals import ServerApprover, approval_routes
from agentos.server.auth import ApiAudit, Authenticator, Sleep
from agentos.server.config import ConfigApi
from agentos.server.debug import DebugFiles, DebugLogs
from agentos.server.events import MAX_EVENTS, QUEUE_SIZE, EventHub, Events
from agentos.server.mcp import McpServer
from agentos.server.metrics import Observer, TaskStats, metrics_routes
from agentos.server.tasks import TaskRunner, Tasks
from agentos.store.devices import SqliteDeviceStore
from agentos.web.app import web_routes
from agentos.web.approvals import WebApprovals
from agentos.web.chat import Chat
from agentos.web.configpages import config_pages, needs_key
from agentos.web.errors import Errors
from agentos.web.guard import Guard, WebSettings
from agentos.web.pages import StatusInfo, page_routes
from agentos.web.session import Sessions
from agentos.web.settings import settings_routes
from agentos.web.shell import Shell

DEFAULT_MAX_BODY_BYTES = 256 * 1024
DEFAULT_APPROVAL_TIMEOUT_SECS = 900
DEFAULT_MAX_TASKS_PER_CLIENT = 2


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
    max_tasks_per_client: int = DEFAULT_MAX_TASKS_PER_CLIENT,
    approver: Approver | None = None,
    pending: PendingApprovals | None = None,
    approval_timeout_secs: float = DEFAULT_APPROVAL_TIMEOUT_SECS,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    event_buffer: int = MAX_EVENTS,
    event_queue: int = QUEUE_SIZE,
    logs: DebugLogs | None = None,
    config_text: Callable[[], str | None] = lambda: None,
    sandbox_works: bool = False,
    spend: SpendMeter | None = None,
    sleep: Sleep = asyncio.sleep,
    web: WebSettings | None = None,
    settings: SettingsService | None = None,
    reload: Callable[[], None] = lambda: None,
    status: StatusInfo = StatusInfo(),  # noqa: B008 - a frozen value
) -> Starlette:
    """The API for paired devices and clients. It listens on nothing; the caller serves it.

    Tasks ask `approver`, which defaults to `pending` (a new list if none is given) with the
    approval wait; devices answer what is on `pending` through the API. With `web` (the listen
    address and port) the web interface is served too and every request is host-checked;
    `status` is what its status page shows besides the figures; `config_text` gives the config
    file's text for the debug file. With `settings` the config and key routes are served, and
    `reload` is called after a change that applies to the next task.
    """
    pending = pending if pending is not None else PendingApprovals(clock)
    approver = approver or ServerApprover(pending, approval_timeout_secs)
    hub = EventHub(clock, event_buffer, queue_size=event_queue)
    auth = Authenticator(devices, limiter, sleep)
    api_audit = ApiAudit(audit, user, clock)
    task_service = Tasks(
        auth,
        runner,
        tasks,
        api_audit,
        user,
        approver,
        hub.publish,
        max_running_tasks,
        max_tasks_per_client,
        max_body_bytes,
        spend,
        pending,
        redactor,
    )
    debug = DebugFiles(task_service, audit, api_audit, logs, redactor, clock, config_text)
    events = Events(auth, hub, devices, sleep)
    observer = Observer(tasks, logs, pending, clock, sandbox_works)
    shell = Shell(tasks, user, pending, observer, status, clock)
    sessions = Sessions(devices, auth, api_audit, shell, bool(web and web.public_url))
    config_api = (
        ConfigApi(auth, settings, pending, user, reload, approval_timeout_secs, max_body_bytes)
        if settings
        else None
    )
    if settings:
        sessions.needs_key = lambda: needs_key(settings)
    return Starlette(
        routes=[
            *auth.pairing_routes(api_audit),
            *task_service.routes(),
            *approval_routes(auth, pending, user, redactor, max_body_bytes),
            *events.routes(),
            *McpServer(auth, task_service, tasks, pending, redactor, api_audit, user).routes(),
            *metrics_routes(auth, observer),
            *debug.routes(auth),
            *(config_api.routes() if config_api else []),
            *(
                web_routes(
                    sessions,
                    [
                        *WebApprovals(
                            sessions, pending, user, redactor, approval_timeout_secs
                        ).routes(),
                        *Chat(sessions, task_service, events, audit, debug).routes(),
                        *settings_routes(sessions, devices, api_audit),
                        *(
                            config_pages(sessions, settings, config_api, reload)
                            if settings and config_api
                            else []
                        ),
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
        exception_handlers=Errors(sessions).handlers() if web else None,
    )
