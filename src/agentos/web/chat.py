"""The chat: send a task, read its transcript, follow it live, cancel it."""

from __future__ import annotations

import json

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.cli.format import audit_lines
from agentos.cli.status import shown_folders, shown_trusted
from agentos.core.audit import AuditEvent, AuditLog
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject
from agentos.core.task import Cancelled, Failed, Running, Sender, Succeeded, Task
from agentos.server.debug import DebugFiles
from agentos.server.events import Events
from agentos.server.tasks import TaskRefused, Tasks
from agentos.store.devices import Device
from agentos.web.guard import check_post, read_form
from agentos.web.render import EMPTY, Fragment, join, layout_text, render, terminal_text
from agentos.web.session import COOKIE, Sessions
from agentos.web.shell import Look, character, shortened

_WEB: JsonObject = {"channel": "web"}
AUDIT_LINES = 8  # how many of a task's latest audit lines its panel shows


def _redirect(location: str) -> Response:
    return Response(status_code=303, headers={"Location": location, "Cache-Control": "no-store"})


def _sender(device: Device) -> Sender:
    return Sender(device.name, device.kind, device.id)


def _badge(tone: str, word: str) -> Fragment:
    return render("badge", tone=tone, word=word)


def _entry(
    who: str, body: Fragment, badge: Fragment = EMPTY, *, kind: str = "", after: Fragment = EMPTY
) -> Fragment:
    """One transcript entry; `kind` is its extra class (` me`, ` ai` or ` tool`)."""
    you = kind == " me"
    return render(
        "entry",
        kind=kind,
        label=render("entry_label") if you else EMPTY,
        hide=" visually-hidden" if you else "",
        who=who,
        badge=badge,
        body=body,
        after=after,
    )


def _said(
    who: str, text: str, badge: Fragment = EMPTY, *, kind: str = "", after: Fragment = EMPTY
) -> Fragment:
    return _entry(who, render("entry_text", text=layout_text(text)), badge, kind=kind, after=after)


def _tool_row(summary: str, label: str, text: str, dot: str, *, open_: bool) -> Fragment:
    """A tool call or result as a row that opens on the plain text it holds, in a labelled block."""
    return render(
        "tool_row",
        open=" open" if open_ else "",
        dot=dot,
        summary=summary,
        label=label,
        text=layout_text(text),
    )


def _text(event: AuditEvent, key: str) -> str:
    value = event.detail.get(key)
    return value if isinstance(value, str) else ""


def _answer(event: AuditEvent) -> Fragment:
    who = " on ".join(p for p in (_text(event, "device"), _text(event, "channel")) if p)
    answer = _text(event, "answer")
    tone = "ok" if answer == "approved" else "danger"
    note = "\n".join(p for p in (_text(event, "comment"), _text(event, "reason")) if p)
    return _said(f"Answered by {who}" if who else "Answered", note, _badge(tone, answer))


def _outcome(task: Task) -> Fragment | None:
    match task.status:
        case Succeeded(reply):
            return _said("AgentOS", reply, _badge("ok", "Done"), kind=" ai")
        case Failed(reason):
            return _said("AgentOS", reason, _badge("danger", "Failed"), kind=" ai")
        case Cancelled():
            return _said(
                "AgentOS", "The task was cancelled.", _badge("danger", "Cancelled"), kind=" ai"
            )
        case Running():
            return None


def _record(event: AuditEvent, task: Task) -> Fragment | None:
    """How one audit record reads in the transcript; `None` for records it does not show."""
    tool = _text(event, "tool")
    match event.kind:
        case "task_started":
            sender = task.origin.sender
            return _said(
                f"{sender.name if sender else 'You'} asked", _text(event, "input"), kind=" me"
            )
        case "tool_called":
            args = json.dumps(event.detail.get("args"), sort_keys=True, ensure_ascii=False)
            row = _tool_row("Arguments", f"Plain text sent to {tool}.", args, "idle", open_=False)
            return _entry(f"Tool {tool}", row, kind=" tool")
        case "tool_returned":
            result = _text(event, "output") or _text(event, "error")
            ok = event.outcome == "ok"
            tone, word = ("ok", "OK") if ok else ("danger", "Error")
            label = f"Plain text from {tool}. Not written by AgentOS."
            row = _tool_row(
                "Output" if ok else "Error", label, result, "" if ok else "stop", open_=True
            )
            return _entry(f"{tool} result", row, _badge(tone, word), kind=" tool")
        case "tool_rejected":
            return _said(f"{tool} refused", _text(event, "reason"), _badge("danger", "Refused"))
        case "approval_requested":
            asked = f"{_text(event, 'summary')}\n{_text(event, 'reason')}"
            review = render("link", href="/approve", label="Review in Approvals")
            after = review if isinstance(task.status, Running) else EMPTY
            return _said(
                f"Approval needed for {tool}", asked, _badge("warn", "Waiting"), after=after
            )
        case "approval_answered":
            return _answer(event)
        case "task_cancelled":
            return _said(f"Cancelled by {event.actor.name}", "", _badge("danger", "Cancelled"))
        case "task_finished":
            return _outcome(task)
        case _:
            return None


def _waiting(events: list[AuditEvent]) -> AuditEvent | None:
    """The approval request the task is still waiting on, if any."""
    asked = None
    for event in events:
        if event.kind == "approval_requested":
            asked = event
        elif event.kind == "approval_answered":
            asked = None
    return asked


def _state(task: Task, asked: AuditEvent | None) -> tuple[str, str, str]:
    """The word, the status dot style and the character's pose for a task's state."""
    match task.status:
        case Running() if asked is not None:
            return "Waiting for you", "wait", "waiting"
        case Running():
            return "Running", "run", "thinking"
        case Succeeded():
            return "Done", "", "done"
        case Failed():
            return "Failed", "stop", "lost"
        case Cancelled():
            return "Cancelled", "idle", "refused"


def _items(texts: list[str], none: str, *, raw: bool = False) -> Fragment:
    """A list of lines, or a short sentence when there are none; `raw` lines are escaped already."""
    if not texts:
        return render("task_none", text=none)
    items = join(render("task_item", text=terminal_text(t) if raw else t) for t in texts)
    return render("task_list", items=items)


class Chat:
    """The pages and forms that send, show and cancel tasks, for a signed-in browser."""

    def __init__(
        self, sessions: Sessions, tasks: Tasks, events: Events, audit: AuditLog, debug: DebugFiles
    ) -> None:
        self._sessions = sessions
        self._tasks = tasks
        self._events = events
        self._audit = audit
        self._debug = debug

    def routes(self) -> list[Route]:
        return [
            Route("/chat", self._form, methods=["GET"]),
            Route("/chat", self._send, methods=["POST"]),
            Route("/task/{id}", self._task, methods=["GET"]),
            Route("/task/{id}/events", self._follow, methods=["GET"]),
            Route("/task/{id}/cancel", self._cancel, methods=["POST"]),
            Route("/task/{id}/debug", self._debug_file, methods=["POST"]),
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
        return self._sessions.chat_page(signed[0], request, "chat")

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
        events = self._audit.for_task(task.id)
        records = (_record(e, task) for e in events)
        asked = _waiting(events) if running else None
        word, dot, pose = _state(task, asked)
        look = Look.of(device)
        body = render(
            "task",
            state=word,
            dot=dot,
            task=str(task.id),
            stream=f"/task/{task.id}/events?after={latest}" if running else "",
            entries=join(entry for entry in records if entry is not None),
            waiting=self._waiting_card(asked, look) if asked else EMPTY,
            lost=render("task_lost") if running else EMPTY,
            noscript=render("noscript") if running else EMPTY,
            debug=render(
                "debug_download", task=str(task.id), form_token=self._sessions.tokens.issue(cookie)
            ),
        )
        panel = self._panel(task, events, look, pose, cookie)
        return self._sessions.shell.page(
            device, shortened(task.input), "task", body, task=task.id, panel=panel
        )

    def _waiting_card(self, asked: AuditEvent, look: Look) -> Fragment:
        return render(
            "task_waiting",
            character=character(look, "waiting", bob=True),
            asked=f"{_text(asked, 'summary')}\n{_text(asked, 'reason')}".strip(),
        )

    def _panel(
        self, task: Task, events: list[AuditEvent], look: Look, pose: str, cookie: str
    ) -> Fragment:
        shell = self._sessions.shell
        status = shell.status
        trusted = shown_trusted(len(status.trusted))
        if status.trusted:
            trusted += f": {', '.join(status.trusted)}"
        connection = (
            Fragment("Connected")
            if shell.sandbox_works()
            else render("link", href="/status", label="Needs attention")
        )
        calls = [_text(e, "tool") for e in events if e.kind == "tool_called"]
        running = isinstance(task.status, Running)
        return render(
            "task_panel",
            character=character(look, pose),
            name=look.assistant,
            connection=connection,
            calls=_items(calls, "No tool calls yet."),
            cancel=self._cancel_form(task.id, cookie) if running else EMPTY,
            folders=terminal_text(shown_folders(status.folders)),
            trusted=terminal_text(trusted),
            audit=_items(audit_lines(events[-AUDIT_LINES:]), "Nothing recorded yet.", raw=True),
            task=str(task.id),
            devices=_items(self._sessions.device_names(), "No devices."),
        )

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

    async def _debug_file(self, request: Request) -> Response:
        if (signed := self._signed_in(request)) is None:
            return _redirect("/")
        device, cookie = signed
        form = await read_form(request)
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return refusal
        task = self._find(request, device)
        if task is None:
            return self._not_found(device)
        return self._debug.export(task, _sender(device))
