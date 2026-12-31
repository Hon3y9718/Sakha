"""The devices, status and history pages; the only change is a revoke, after a confirm view."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urlencode

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.cli.format import REQUEST_CHARS, clock_text, log_lines, short, status_word
from agentos.cli.status import shown_folders, shown_trusted
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.logctx import log_event
from agentos.core.task import Sender
from agentos.core.time import Timestamp
from agentos.server.auth import ApiAudit, address_of
from agentos.server.metrics import LogStats, Observer, spend_text
from agentos.server.tasks import TaskReader
from agentos.store.devices import Device, SqliteDeviceStore
from agentos.store.logs import LogRow
from agentos.web.app import notice_tone
from agentos.web.guard import check_post, read_form
from agentos.web.render import EMPTY, Fragment, join, render, terminal_text
from agentos.web.session import COOKIE, Sessions
from agentos.web.shell import money, tokens_today

TASK_PAGE = "/task/"  # the web page of one task; `/tasks` is the API
PAGE_SIZE = 20
LOG_PAGE_SIZE = 50
MAX_PAGE = 1000
SEARCH_SCAN = MAX_PAGE * PAGE_SIZE  # the most tasks a history search reads

_events = logging.getLogger("agentos.events")
_OWN = "This is the browser you are using; it will be signed out."
_STATE = {"succeeded": "ok", "failed": "danger", "running": "warn", "cancelled": ""}


@dataclass(frozen=True, slots=True)
class StatusInfo:
    """What the status page shows that the server's figures do not hold: settings, never a key."""

    model: str = "unknown"
    folders: tuple[str, ...] = ()
    trusted: tuple[str, ...] = ()
    daily_limit: Decimal | None = None
    token_budget: int | None = None


class FilterError(ValueError):
    """A log filter the user typed is not a task id or a time."""


def _redirect(path: str) -> Response:
    return Response(status_code=303, headers={"Location": path, "Cache-Control": "no-store"})


def _page_number(query: Mapping[str, str]) -> int:
    text = query.get("page", "")
    number = int(text) if text.isascii() and text.isdigit() else 0
    return number if 1 <= number <= MAX_PAGE else 1


def _link(href: str, label: str) -> Fragment:
    return render("link", href=href, label=label)


def _pager(path: str, filters: Mapping[str, str], number: int, more: bool) -> Fragment:
    def to(target: int) -> str:
        return f"{path}?{urlencode({**filters, 'page': target})}"

    newer = _link(to(number - 1), "Newer") if number > 1 else EMPTY
    older = _link(to(number + 1), "Older") if more else EMPTY
    return render("pager", newer=newer, older=older)


def _moment(text: str) -> Timestamp:
    try:
        parsed = datetime.fromisoformat(text)
        return Timestamp(int(parsed.replace(tzinfo=parsed.tzinfo or UTC).timestamp() * 1000))
    except ValueError, OverflowError, OSError:
        raise FilterError(f"{text!r} is not a time like 2026-12-24T09:00 (UTC)") from None


class Pages:
    """The routes of the three views, over the stores the API uses."""

    def __init__(
        self,
        sessions: Sessions,
        devices: SqliteDeviceStore,
        audit: ApiAudit,
        observer: Observer,
        status: StatusInfo,
        tasks: TaskReader,
        logs: LogStats | None,
        user: UserId,
    ) -> None:
        self._sessions = sessions
        self._devices = devices
        self._audit = audit
        self._observer = observer
        self._status = status
        self._tasks = tasks
        self._logs = logs
        self._user = user

    def _shown(self, device: Device, main: Fragment, title: str) -> Response:
        return self._sessions.shell.page(device, title, title.lower(), main)

    def routes(self) -> list[Route]:
        """`/devices`, `/devices/revoke` (confirm view and POST), `/status`, `/history`, `/logs`."""
        return [
            Route("/devices", self._devices_page),
            Route("/devices/revoke", self._confirm_revoke, methods=["GET"]),
            Route("/devices/revoke", self._revoke, methods=["POST"]),
            Route("/status", self._status_page),
            Route("/account", self._account),
            Route("/history", self._history),
            Route("/logs", self._logs_page),
        ]

    async def _devices_page(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        rows = [
            self._device_row(listed, listed.name == device.name)
            for listed in self._devices.list_devices()
        ]
        return self._shown(device, render("devices", rows=join(rows)), "Devices")

    def _device_row(self, device: Device, mine: bool) -> Fragment:
        name = render("this_browser", name=device.name) if mine else device.name
        seen = "never" if device.last_seen is None else clock_text(device.last_seen)
        return render(
            "device_row",
            name=name,
            value=device.name,
            kind=device.kind.value,
            paired=clock_text(device.paired_at),
            seen=seen,
        )

    async def _confirm_revoke(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        target = next(
            (d for d in self._devices.list_devices() if d.name == request.query_params.get("name")),
            None,
        )
        if target is None:
            return _redirect("/devices")
        body = render(
            "device_revoke",
            name=target.name,
            value=target.name,
            kind=target.kind.value,
            warning=_OWN if target.name == device.name else "",
            form_token=self._sessions.tokens.issue(request.cookies[COOKIE]),
        )
        return self._shown(device, body, "Devices")

    def _forbidden(self, device: Device, status: int) -> Response:
        body = render(
            "message", title="Not allowed", text="That request was refused. Nothing changed."
        )
        return self._sessions.shell.page(device, "Not allowed", "message", body, status)

    async def _account(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        seen = "never" if device.last_seen is None else clock_text(device.last_seen)
        body = render(
            "account",
            name=device.name,
            kind=device.kind.value,
            paired=clock_text(device.paired_at),
            seen=seen,
        )
        return self._shown(device, body, "Account")

    async def _revoke(self, request: Request) -> Response:
        form = await read_form(request)
        if (device := self._sessions.device(request)) is None:
            address = address_of(request)
            log_event(_events, "web_refused", logging.WARNING, address=address, reason="session")
            return Response(status_code=403)
        cookie = request.cookies[COOKIE]
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return self._forbidden(device, refusal.status_code)
        name = form.get("name", "")
        if not any(listed.name == name for listed in self._devices.list_devices()):
            return _redirect("/devices")
        self._audit.record(
            Sender(device.name, device.kind),
            "device_revoked",
            None,
            {"channel": "web", "revoked": name},
        )
        self._devices.revoke(name)
        if name != device.name:
            return _redirect("/devices")
        response = _redirect("/")
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return response

    async def _status_page(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        figures = self._observer.collect()
        info = self._status
        trusted = shown_trusted(len(info.trusted))
        if info.trusted:
            trusted += f": {', '.join(info.trusted)}"
        today = spend_text(figures.spend_today, figures.unpriced_today)
        if info.daily_limit is not None and not figures.unpriced_today:
            today += f" of {money(info.daily_limit)}"
        body = render(
            "status",
            model=info.model,
            folders=terminal_text(shown_folders(info.folders)),
            trusted=terminal_text(trusted),
            sandbox="works" if figures.sandbox_works else "unavailable",
            sandbox_tone="ok" if figures.sandbox_works else "danger",
            today=today,
            month=spend_text(figures.spend_month, figures.unpriced_month),
            tokens=tokens_today(figures.tokens_today, info.token_budget),
            running=str(figures.running_tasks),
            pending=str(figures.pending_approvals),
        )
        return self._shown(device, body, "Status")

    async def _history(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        number = _page_number(request.query_params)
        search = request.query_params.get("q", "").strip()
        if search:
            needle = search.casefold()
            every = self._tasks.recent(self._user, SEARCH_SCAN)
            found = [task for task in every if needle in task.input.casefold()]
            found = found[: number * PAGE_SIZE + 1]
        else:
            found = self._tasks.recent(self._user, number * PAGE_SIZE + 1)
        rows = [
            render(
                "history_row",
                task=f"{TASK_PAGE}{task.id}",
                logs=f"/logs?{urlencode({'task': str(task.id)})}",
                id=str(task.id),
                when=clock_text(task.created_at),
                state=_STATE[status_word(task)],
                status=status_word(task),
                request=terminal_text(short(task.input, REQUEST_CHARS)),
            )
            for task in found[(number - 1) * PAGE_SIZE : number * PAGE_SIZE]
        ]
        pager = _pager(
            "/history", {"q": search} if search else {}, number, len(found) > number * PAGE_SIZE
        )
        empty = "No tasks match that search." if search else "No tasks yet."
        listed = (
            render("history_table", rows=join(rows)) if rows else render("history_none", text=empty)
        )
        body = render("history", q=search, list=listed, pager=pager)
        return self._shown(device, body, "History")

    async def _logs_page(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        query = request.query_params
        number = _page_number(query)
        try:
            task, since, until = self._filters(query)
        except FilterError as error:
            return self._log_view(device, str(error), [], EMPTY, {}, 400)
        filters = {
            "task": str(task) if task else "",
            "since": clock_text(since).replace(" ", "T") if since else "",
            "until": clock_text(until).replace(" ", "T") if until else "",
        }
        rows = (
            self._logs.recent(
                task,
                None,
                LOG_PAGE_SIZE + 1,
                offset=(number - 1) * LOG_PAGE_SIZE,
                since=since,
                until=until,
            )
            if self._logs
            else []
        )
        shown = list(reversed(rows[-LOG_PAGE_SIZE:]))
        kept = {name: value for name, value in filters.items() if value}
        pager = _pager("/logs", kept, number, len(rows) > LOG_PAGE_SIZE)
        return self._log_view(device, "", shown, pager, filters, 200)

    def _filters(
        self, query: Mapping[str, str]
    ) -> tuple[TaskId | None, Timestamp | None, Timestamp | None]:
        try:
            task = TaskId.parse(query["task"].strip()) if query.get("task", "").strip() else None
        except TaskIdError:
            raise FilterError("That is not a task id.") from None
        since, until = (query.get(name, "").strip() for name in ("since", "until"))
        return task, _moment(since) if since else None, _moment(until) if until else None

    def _log_view(
        self,
        device: Device,
        notice: str,
        rows: list[LogRow],
        pager: Fragment,
        filters: Mapping[str, str],
        status: int,
    ) -> Response:
        lines = join([render("line", text=terminal_text(text)) for text in log_lines(rows)])
        body = render(
            "logs",
            tone=notice_tone(status),
            task=filters.get("task", ""),
            since=filters.get("since", ""),
            until=filters.get("until", ""),
            notice=notice,
            lines=EMPTY if notice else lines,
            pager=pager,
        )
        response = self._shown(device, body, "Logs")
        response.status_code = status
        return response


def page_routes(
    sessions: Sessions,
    devices: SqliteDeviceStore,
    audit: ApiAudit,
    observer: Observer,
    status: StatusInfo,
    tasks: TaskReader,
    logs: LogStats | None,
    user: UserId,
) -> list[Route]:
    """The routes of the devices, status and history views."""
    return Pages(sessions, devices, audit, observer, status, tasks, logs, user).routes()
