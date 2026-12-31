"""The debug file of a task, at the summary level, for a paired device (API and web)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.audit import AuditLog
from agentos.core.debug import DebugLevel
from agentos.core.devices import DeviceKind
from agentos.core.secrets import Redactor
from agentos.core.task import Sender, Task
from agentos.core.time import Clock
from agentos.server.auth import ApiAudit, Authenticator
from agentos.server.metrics import LogStats
from agentos.server.tasks import Tasks
from agentos.store.debugzip import SERVER_ORIGIN, LogReader, debug_zip


class DebugLogs(LogStats, LogReader, Protocol):
    """The log table, as the status figures and the debug file read it."""


class DebugFiles:
    """Builds the summary debug zip of one task; only a `device` may have it (invariant 8)."""

    def __init__(
        self,
        tasks: Tasks,
        audit: AuditLog,
        api_audit: ApiAudit,
        logs: LogReader | None,
        redactor: Redactor,
        clock: Clock,
        config_text: Callable[[], str | None],
    ) -> None:
        self._tasks = tasks
        self._audit = audit
        self._api_audit = api_audit
        self._logs = logs
        self._redactor = redactor
        self._clock = clock
        self._config_text = config_text

    def routes(self, auth: Authenticator) -> list[Route]:
        return [Route("/tasks/{id}/debug", auth.required(self._read), methods=["GET"])]

    async def _read(self, request: Request, sender: Sender) -> Response:
        if sender.kind is not DeviceKind.DEVICE:
            return JSONResponse({"error": "only a paired device may export"}, status_code=403)
        task = self._tasks.find(request.path_params["id"], sender)
        if task is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return self.export(task, sender)

    def export(self, task: Task, sender: Sender) -> Response:
        """The zip as a download, audited; the caller has checked that `sender` is a device."""
        name = f"agentos-debug-{task.id}.zip"
        self._api_audit.record(
            sender,
            "debug_exported",
            None,
            {"tasks": [str(task.id)], "level": DebugLevel.SUMMARY.value, "file": name},
        )
        moment = datetime.fromtimestamp(self._clock.now().millis / 1000, UTC)
        body = debug_zip(
            [task],
            self._audit,
            self._logs,
            DebugLevel.SUMMARY,
            self._redactor,
            self._config_text(),
            moment,
            SERVER_ORIGIN,
        )
        return Response(
            body,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "Cache-Control": "no-store",
            },
        )
