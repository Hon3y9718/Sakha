"""Task routes: send a task, list them, read one, cancel one. Each sender sees what it may."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Protocol

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.approval import Approver
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display, strip_hiding
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.logctx import log_event
from agentos.core.pending import PendingApprovals
from agentos.core.pricing import SpendMeter
from agentos.core.reporter import AgentEvent, Reporter, TaskStarted
from agentos.core.secrets import Redactor
from agentos.core.task import (
    MAX_INPUT_BYTES,
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Origin,
    Running,
    Sender,
    Succeeded,
    Task,
    TaskStatus,
    UserCommand,
)
from agentos.server.auth import (
    ApiAudit,
    Authenticator,
    bad_request,
    json_text,
    read_limited,
    too_large,
)

LIST_LIMIT = 50
_SCAN_LIMIT = 1000  # how far back to look for the tasks a client may see
_CANCEL_WAIT_SECONDS = 5

_events = logging.getLogger("agentos.events")


class TaskRunner(Protocol):
    """Whatever records a task, runs it and records how it ended (the runtime)."""

    async def run_task(
        self, text: str, *, approver: Approver, reporter: Reporter, origin: Origin
    ) -> tuple[Task, TaskStatus]:
        """Runs one task to its end."""
        ...


class TaskReader(Protocol):
    """Where task records are read from."""

    def recent(self, user: UserId, limit: int) -> list[Task]:
        """That user's tasks, newest first."""
        ...

    def get(self, user: UserId, task: TaskId) -> Task | None:
        """One of that user's tasks."""
        ...


def can_see(viewer: Sender, origin: Origin) -> bool:
    """A device sees every task of the user; a client only the tasks it sent itself."""
    return (
        viewer.kind is DeviceKind.DEVICE
        or (origin.sender is not None
        and origin.sender.is_same_device(viewer))
    )


def _channel(origin: Origin) -> str:
    match origin:
        case UserCommand(channel):
            return channel.value
        case FromOrder():
            return "order"


def _view(task: Task, waiting: str | None = None) -> JsonObject:
    sender = task.origin.sender
    view: JsonObject = {
        "id": str(task.id),
        "input": task.input,
        "sender": {"name": sender.name, "kind": sender.kind.value} if sender else None,
        "channel": _channel(task.origin),
        "created_at": task.created_at.millis,
        "finished_at": task.finished_at.millis if task.finished_at else None,
    }
    match task.status:
        case Running():
            view["status"] = "running"
            if waiting is not None:
                view["waiting"] = waiting
        case Succeeded(reply):
            view |= {"status": "succeeded", "reply": reply}
        case Failed(reason):
            view |= {"status": "failed", "reason": reason}
        case Cancelled():
            view["status"] = "cancelled"
    return view


def _not_found() -> Response:
    return JSONResponse({"error": "not found"}, status_code=404)


class TaskRefused(Exception):
    """A task was not started: the HTTP status to answer with and the reason."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class _Submission:
    """Watches a task: shares its events, records the sender's submission, hands back the new id."""

    def __init__(
        self,
        sender: Sender,
        audit: ApiAudit,
        publish: Callable[[Sender, AgentEvent], None],
        detail: JsonObject,
    ) -> None:
        self._sender = sender
        self._audit = audit
        self._publish = publish
        self._detail = detail
        self.started: asyncio.Future[TaskId] = asyncio.get_running_loop().create_future()

    def report(self, event: AgentEvent) -> None:
        """Takes the agent's events; the start is also audited and answers the sender."""
        self._publish(self._sender, event)
        if isinstance(event, TaskStarted):
            self._audit.record(self._sender, "task_submitted", event.task, self._detail)
            self.started.set_result(event.task)


class Tasks:
    """Starts, finds and cancels tasks; the API and the web interface share one of these."""

    def __init__(
        self,
        auth: Authenticator,
        runner: TaskRunner,
        tasks: TaskReader,
        audit: ApiAudit,
        user: UserId,
        approver: Approver,
        publish: Callable[[Sender, AgentEvent], None],
        max_running: int,
        max_per_client: int,
        max_body: int,
        spend: SpendMeter | None,
        pending: PendingApprovals,
        redactor: Redactor,
    ) -> None:
        self._auth = auth
        self._runner = runner
        self._tasks = tasks
        self._audit = audit
        self._user = user
        self._approver = approver
        self._publish = publish
        self._max_running = max_running
        self._max_per_client = max_per_client
        self._max_body = max_body
        self._spend = spend
        self._pending = pending
        self._redactor = redactor
        self._of_client: dict[asyncio.Task[object], Sender] = {}
        self._running: set[asyncio.Task[object]] = set()
        self._by_id: dict[TaskId, asyncio.Task[object]] = {}

    def routes(self) -> list[Route]:
        required = self._auth.required
        return [
            Route("/tasks", required(self.send), methods=["POST"]),
            Route("/tasks", required(self.list), methods=["GET"]),
            Route("/tasks/{id}", required(self.read), methods=["GET"]),
            Route("/tasks/{id}/cancel", required(self.cancel), methods=["POST"]),
        ]

    @property
    def max_body(self) -> int:
        """The most bytes a request that sends a task may have."""
        return self._max_body

    async def send(self, request: Request, sender: Sender) -> Response:
        body = await read_limited(request, self._max_body)
        if body is None:
            return too_large()
        text = json_text(body, "text")
        if text is None:
            return bad_request("send a JSON object with some text")
        try:
            task_id = await self.start(text, sender, {})
        except TaskRefused as refused:
            return JSONResponse({"error": refused.reason}, status_code=refused.status)
        return JSONResponse({"id": str(task_id)}, status_code=202)

    async def start(self, text: str, sender: Sender, detail: JsonObject) -> TaskId:
        """Starts a task for `sender` and returns its id, or raises `TaskRefused`.

        `detail` goes into the audit record of the submission.
        """
        if not text.strip() or strip_hiding(text)[1]:
            raise TaskRefused(400, "send some text and no control characters")
        if len(text.encode()) > MAX_INPUT_BYTES:
            raise TaskRefused(413, "the request is too large")
        if self._spend is not None and self._spend.limit_reached:
            raise TaskRefused(429, "today's spend limit is reached")
        if len(self._running) >= self._max_running:
            raise TaskRefused(503, "busy: too many tasks are running")
        held = sum(1 for owner in self._of_client.values() if owner == sender)
        if held >= self._max_per_client:
            raise TaskRefused(
                429, f"this client already has {held} tasks running or waiting; wait for one"
            )
        submission = _Submission(sender, self._audit, self._publish, detail)
        running = asyncio.create_task(
            self._runner.run_task(
                text,
                approver=self._approver,
                reporter=submission,
                origin=UserCommand(Channel.API, sender),
            )
        )
        self._running.add(running)
        if sender.kind is DeviceKind.CLIENT:
            self._of_client[running] = sender
        running.add_done_callback(self._ended)
        await asyncio.wait({running, submission.started}, return_when=asyncio.FIRST_COMPLETED)
        if not submission.started.done():
            raise TaskRefused(500, "the task could not be started")
        task_id = submission.started.result()
        self._by_id[task_id] = running
        running.add_done_callback(lambda _done: self._by_id.pop(task_id, None))
        return task_id

    def _ended(self, done: asyncio.Task[object]) -> None:
        self._running.discard(done)
        self._of_client.pop(done, None)
        if not done.cancelled() and (error := done.exception()) is not None:
            log_event(_events, "task_error", logging.ERROR, error=type(error).__name__)

    def _view(self, task: Task) -> JsonObject:
        """The task as the API shows it, with the name of the tool it waits on, if any."""
        tool = next((r.tool for r in self._pending.pending() if r.task == task.id), None)
        shown = None if tool is None else escape_for_display(self._redactor.redact(tool))
        return _view(task, shown)

    async def list(self, _request: Request, sender: Sender) -> Response:
        seen = [
            self._view(t)
            for t in self._tasks.recent(self._user, _SCAN_LIMIT)
            if can_see(sender, t.origin)
        ]
        return JSONResponse({"tasks": seen[:LIST_LIMIT]})

    def find(self, raw_id: str, sender: Sender) -> Task | None:
        """The task with that id, if it exists and `sender` may see it."""
        try:
            task_id = TaskId.parse(raw_id)
        except TaskIdError:
            return None
        task = self._tasks.get(self._user, task_id)
        return task if task is not None and can_see(sender, task.origin) else None

    async def read(self, request: Request, sender: Sender) -> Response:
        task = self.find(request.path_params["id"], sender)
        return _not_found() if task is None else JSONResponse(self._view(task))

    async def stop(self, task: TaskId, sender: Sender, detail: JsonObject) -> bool:
        """Cancels a running task as Ctrl+C does, and audits it; False if it is not running."""
        running = self._by_id.get(task)
        if running is None:
            return False
        self._audit.record(sender, "task_cancelled", task, detail)
        running.cancel()
        await asyncio.wait({running}, timeout=_CANCEL_WAIT_SECONDS)
        return True

    async def cancel(self, request: Request, sender: Sender) -> Response:
        task = self.find(request.path_params["id"], sender)
        if task is None:
            return _not_found()
        if not await self.stop(task.id, sender, {}):
            return JSONResponse({"error": "the task is not running"}, status_code=409)
        ended = self._tasks.get(self._user, task.id)
        return JSONResponse(self._view(ended or task))
