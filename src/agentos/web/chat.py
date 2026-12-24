"""The chat: send a task, read its transcript, follow it live, cancel it."""

from __future__ import annotations

import json

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.core.audit import AuditEvent, AuditLog
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject
from agentos.core.task import Cancelled, Failed, Running, Sender, Succeeded, Task
from agentos.server.events import Events
from agentos.server.tasks import TaskRefused, Tasks
from agentos.store.devices import Device
from agentos.web.guard import check_post, read_form
from agentos.web.render import EMPTY, Fragment, join, layout_text, render
from agentos.web.session import COOKIE, Sessions

_WEB: JsonObject = {"channel": "web"}


def _redirect(location: str) -> Response:
    return Response(status_code=303, headers={"Location": location, "Cache-Control": "no-store"})


def _sender(device: Device) -> Sender:
    return Sender(device.name, device.kind)


def _badge(tone: str, word: str) -> Fragment:
    return render("badge", tone=tone, word=word)


def _entry(
    who: str, text: str, badge: Fragment = EMPTY, *, tool: bool = False, after: Fragment = EMPTY
) -> Fragment:
    kind = " tool" if tool else ""
    return render("entry", kind=kind, who=who, badge=badge, text=layout_text(text), after=after)


def _text(event: AuditEvent, key: str) -> str:
    value = event.detail.get(key)
    return value if isinstance(value, str) else ""


def _answer(event: AuditEvent) -> Fragment:
    who = " on ".join(p for p in (_text(event, "device"), _text(event, "channel")) if p)
    answer = _text(event, "answer")
    tone = "ok" if answer == "approved" else "danger"
    note = "\n".join(p for p in (_text(event, "comment"), _text(event, "reason")) if p)
    return _entry(f"Answered by {who}" if who else "Answered", note, _badge(tone, answer))


def _outcome(task: Task) -> Fragment | None:
    match task.status:
        case Succeeded(reply):
            return _entry("AgentOS", reply, _badge("ok", "Done"))
        case Failed(reason):
            return _entry("AgentOS", reason, _badge("danger", "Failed"))
        case Cancelled():
            return _entry("AgentOS", "The task was cancelled.", _badge("danger", "Cancelled"))
        case Running():
            return None


def _record(event: AuditEvent, task: Task) -> Fragment | None:
    """How one audit record reads in the transcript; `None` for records it does not show."""
    tool = _text(event, "tool")
    match event.kind:
        case "task_started":
            sender = task.origin.sender
            return _entry(f"{sender.name if sender else 'You'} asked", _text(event, "input"))
        case "tool_called":
            args = json.dumps(event.detail.get("args"), sort_keys=True, ensure_ascii=False)
            return _entry(f"Tool {tool}", args, tool=True)
        case "tool_returned":
            result = _text(event, "output") or _text(event, "error")
            tone, word = ("ok", "OK") if event.outcome == "ok" else ("danger", "Error")
            return _entry(f"{tool} result", result, _badge(tone, word), tool=True)
        case "tool_rejected":
            return _entry(f"{tool} refused", _text(event, "reason"), _badge("danger", "Refused"))
        case "approval_requested":
            asked = f"{_text(event, 'summary')}\n{_text(event, 'reason')}"
            review = render("link", href="/approve", label="Review in Approvals")
            after = review if isinstance(task.status, Running) else EMPTY
            return _entry(
                f"Approval needed for {tool}", asked, _badge("warn", "Waiting"), after=after
            )
        case "approval_answered":
            return _answer(event)
        case "task_cancelled":
            return _entry(f"Cancelled by {event.actor.name}", "", _badge("danger", "Cancelled"))
        case "task_finished":
            return _outcome(task)
        case _:
            return None


class Chat:
    """The pages and forms that send, show and cancel tasks, for a signed-in browser."""

    def __init__(self, sessions: Sessions, tasks: Tasks, events: Events, audit: AuditLog) -> None:
        self._sessions = sessions
        self._tasks = tasks
        self._events = events
        self._audit = audit

    def routes(self) -> list[Route]:
        return [
            Route("/chat", self._form, methods=["GET"]),
            Route("/chat", self._send, methods=["POST"]),
            Route("/task/{id}", self._task, methods=["GET"]),
            Route("/task/{id}/events", self._follow, methods=["GET"]),
            Route("/task/{id}/cancel", self._cancel, methods=["POST"]),
        ]

    def _message(self, device: Device, status: int, title: str, text: str) -> Response:
        body = render("message", title=title, text=text)
        return self._sessions.shell.page(device, title, "message", body, status)

    def _not_found(self, device: Device) -> Response:
        return self._message(device, 404, "No such task", "There is no task with that address.")

    def _signed_in(self, request: Request) -> tuple[Device, str] | None:
        device = self._sessions.device(request)
        return None if device is None else (device, request.cookies[COOKIE])

    def _find(self, request: Request, device: Device) -> Task | None:
        return self._tasks.find(request.path_params["id"], _sender(device))

    async def _form(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        body = render("chat", form_token=self._sessions.tokens.issue(signed[1]))
        return self._sessions.shell.page(signed[0], "Send a task", "chat", body)

    async def _send(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        device, cookie = signed
        form = await read_form(request, self._tasks.max_body)
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return refusal
        try:
            task = await self._tasks.start(form.get("text", ""), _sender(device), _WEB)
        except TaskRefused as refused:
            return self._message(device, refused.status, "The task was not sent", refused.reason)
        return _redirect(f"/task/{task}")

    async def _task(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        device, cookie = signed
        latest = self._events.latest()  # read first: the transcript then holds all up to here
        task = self._find(request, device)
        if task is None:
            return self._not_found(device)
        running = isinstance(task.status, Running)
        records = (_record(e, task) for e in self._audit.for_task(task.id))
        entries = join(entry for entry in records if entry is not None)
        body = render(
            "task",
            status=_badge("warn", "Running") if running else _badge("ok", "Finished"),
            task=str(task.id),
            stream=f"/task/{task.id}/events?after={latest}" if running else "",
            entries=entries,
            cancel=self._cancel_form(task.id, cookie) if running else EMPTY,
            noscript=render("noscript") if running else EMPTY,
        )
        return self._sessions.shell.page(device, "Task", "task", body, task=task.id)

    def _cancel_form(self, task: TaskId, cookie: str) -> Fragment:
        return render("cancel", task=str(task), form_token=self._sessions.tokens.issue(cookie))

    async def _follow(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        device, _ = signed
        if self._find(request, device) is None:
            return Response(status_code=404)
        after = request.query_params.get("after", "")
        if "last-event-id" not in request.headers and after.isascii() and after.isdigit():
            headers = [*request.scope["headers"], (b"last-event-id", after.encode())]
            request = Request({**request.scope, "headers": headers})
        return await self._events.follow(request, _sender(device))

    async def _cancel(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        device, cookie = signed
        form = await read_form(request)
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return refusal
        task = self._find(request, device)
        if task is None:
            return self._not_found(device)
        await self._tasks.stop(task.id, _sender(device), _WEB)
        return _redirect(f"/task/{task.id}")
