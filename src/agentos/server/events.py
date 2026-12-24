"""The event stream: what tasks do as it happens, kept briefly so a dropped stream can resume."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from agentos.core.devices import DeviceKind
from agentos.core.jsonvalue import JsonObject
from agentos.core.logctx import log_event
from agentos.core.reporter import (
    AgentEvent,
    ApprovalAnswered,
    ApprovalAsked,
    ModelCalled,
    ModelSaid,
    ModelSaying,
    TaskFinished,
    TaskStarted,
    ToolFinished,
    ToolStarted,
)
from agentos.core.task import Cancelled, Failed, Running, Sender, Succeeded, TaskStatus
from agentos.core.time import Clock
from agentos.server.auth import Authenticator, Sleep
from agentos.store.devices import SqliteDeviceStore

MAX_EVENTS = 1000
MAX_AGE_MILLIS = 10 * 60_000
QUEUE_SIZE = 256
KEEPALIVE_SECONDS = 15.0  # how often an idle stream proves it is open and re-checks its token

_logger = logging.getLogger("agentos.events")


@dataclass(frozen=True, slots=True)
class _Stored:
    id: int
    at: int
    owner: Sender
    kind: str
    data: JsonObject
    private: bool  # approval events: only a user's device may see them


class _Subscriber:
    def __init__(self, viewer: Sender, size: int) -> None:
        self.viewer = viewer
        self.queue: asyncio.Queue[_Stored | None] = asyncio.Queue(size)

    def wants(self, event: _Stored) -> bool:
        """A device sees everything; a client only its own tasks' events, never an approval."""
        if self.viewer.kind is DeviceKind.DEVICE:
            return True
        return event.owner == self.viewer and not event.private


def _describe(event: AgentEvent) -> tuple[str, JsonObject, bool] | None:
    """The stream's name for an event, its JSON, and whether it is for devices only."""
    base: JsonObject = {"task": str(event.task), "agent": event.agent, "step": event.step}
    match event:
        case TaskStarted(text=text):
            return "task_started", {**base, "text": text}, False
        case ModelSaying(text=text) | ModelSaid(text=text):
            return "model_text", {**base, "text": text}, False
        case ToolStarted(call_id=call, tool=tool, summary=summary):
            return "tool_started", {**base, "call": call, "tool": tool, "summary": summary}, False
        case ToolFinished(call_id=call, tool=tool, ok=ok, brief=brief):
            return (
                "tool_finished",
                {**base, "call": call, "tool": tool, "ok": ok, "brief": brief},
                False,
            )
        case ApprovalAsked(call_id=call, tool=tool, summary=summary, reason=reason):
            asked: JsonObject = {
                **base,
                "call": call,
                "tool": tool,
                "summary": summary,
                "reason": reason,
            }
            return "approval_asked", asked, True
        case ApprovalAnswered(call_id=call, answer=answer, comment=comment):
            answered: JsonObject = {
                **base,
                "call": call,
                "answer": answer.value,
                "comment": comment,
            }
            return "approval_answered", answered, True
        case TaskFinished(status=status):
            return "task_finished", {**base, **_status(status)}, False
        case ModelCalled():
            return None


def _status(status: TaskStatus) -> JsonObject:
    match status:
        case Succeeded(reply):
            return {"status": "succeeded", "reply": reply}
        case Failed(reason):
            return {"status": "failed", "reason": reason}
        case Cancelled() | Running():
            return {"status": type(status).__name__.lower()}


class EventHub:
    """Takes each task's events, keeps the latest, and hands them to the open streams.

    `publish` never waits: a stream whose queue is full is closed, not waited for.
    """

    def __init__(
        self,
        clock: Clock,
        max_events: int = MAX_EVENTS,
        max_age_millis: int = MAX_AGE_MILLIS,
        queue_size: int = QUEUE_SIZE,
    ) -> None:
        self._clock = clock
        self._max_events = max_events
        self._max_age = max_age_millis
        self._queue_size = queue_size
        self._kept: deque[_Stored] = deque()
        self._next = 1
        self._subscribers: list[_Subscriber] = []

    def publish(self, owner: Sender, event: AgentEvent) -> None:
        """Records one event of a task sent by `owner` and passes it to the open streams."""
        described = _describe(event)
        if described is None:
            return
        kind, data, private = described
        now = self._clock.now().millis
        stored = _Stored(self._next, now, owner, kind, data, private)
        self._next += 1
        self._kept.append(stored)
        self._prune(now)
        for subscriber in tuple(self._subscribers):
            if not subscriber.wants(stored):
                continue
            try:
                subscriber.queue.put_nowait(stored)
            except asyncio.QueueFull:
                self._drop(subscriber)

    def subscribe(
        self, viewer: Sender, last_id: int | None
    ) -> tuple[_Subscriber, list[_Stored], bool]:
        """A new stream's queue, the events it missed, and whether it missed some it cannot get."""
        self._prune(self._clock.now().millis)
        subscriber = _Subscriber(viewer, self._queue_size)
        oldest = self._kept[0].id if self._kept else self._next
        reload = last_id is not None and not oldest - 1 <= last_id <= self._next - 1
        missed = (
            []
            if last_id is None or reload
            else [e for e in self._kept if e.id > last_id and subscriber.wants(e)]
        )
        self._subscribers.append(subscriber)
        return subscriber, missed, reload

    def unsubscribe(self, subscriber: _Subscriber) -> None:
        """Forgets a stream that has ended."""
        if subscriber in self._subscribers:
            self._subscribers.remove(subscriber)

    def latest(self) -> int:
        """The id of the newest event, or 0 if there has been none."""
        return self._next - 1

    def _drop(self, subscriber: _Subscriber) -> None:
        self.unsubscribe(subscriber)
        while not subscriber.queue.empty():
            subscriber.queue.get_nowait()
        subscriber.queue.put_nowait(None)  # tells the stream to end
        log_event(_logger, "event_stream_full", logging.WARNING, device=subscriber.viewer.name)

    def _prune(self, now: int) -> None:
        while self._kept and (
            len(self._kept) > self._max_events or now - self._kept[0].at > self._max_age
        ):
            self._kept.popleft()


def _frame(event: _Stored) -> str:
    return f"id: {event.id}\nevent: {event.kind}\ndata: {json.dumps(event.data)}\n\n"


def _last_id(request: Request) -> int | str | None:
    """The `Last-Event-ID` as a number, `None` if absent, or the text if it is no number."""
    text = request.headers.get("last-event-id")
    if text is None:
        return None
    return int(text) if text.isascii() and text.isdigit() else text


class _Events:
    def __init__(
        self, auth: Authenticator, hub: EventHub, devices: SqliteDeviceStore, sleep: Sleep
    ) -> None:
        self._auth = auth
        self._hub = hub
        self._devices = devices
        self._sleep = sleep

    def routes(self) -> list[Route]:
        return [Route("/events", self._auth.required(self.follow), methods=["GET"])]

    async def follow(self, request: Request, sender: Sender) -> Response:
        last = _last_id(request)
        known = self._identity(sender)
        subscriber, missed, reload = self._hub.subscribe(
            sender, last if isinstance(last, int) else None
        )
        reload = reload or isinstance(last, str)
        body = self._stream(subscriber, missed, reload, sender, known)
        return StreamingResponse(
            body,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    def _identity(self, sender: Sender) -> int | None:
        """When this device was paired, so a revoked and re-paired name is not the same stream."""
        for device in self._devices.list_devices():
            if device.name == sender.name and device.kind is sender.kind:
                return device.paired_at.millis
        return None

    def _still_paired(self, sender: Sender, known: int | None) -> bool:
        return known is not None and self._identity(sender) == known

    async def _stream(
        self,
        subscriber: _Subscriber,
        missed: list[_Stored],
        reload: bool,
        sender: Sender,
        known: int | None,
    ) -> AsyncGenerator[str]:
        getter = asyncio.create_task(subscriber.queue.get())
        try:
            if reload:
                yield f"id: {self._hub.latest()}\nevent: reload\ndata: {{}}\n\n"
            for event in missed:
                if not self._still_paired(sender, known):
                    return
                yield _frame(event)
            while True:
                ticker = asyncio.ensure_future(self._sleep(KEEPALIVE_SECONDS))
                await asyncio.wait({getter, ticker}, return_when=asyncio.FIRST_COMPLETED)
                ticker.cancel()
                if not self._still_paired(sender, known):
                    return
                if not getter.done():
                    yield ": keep-alive\n\n"
                    continue
                event = getter.result()
                if event is None:
                    return
                yield _frame(event)
                getter = asyncio.create_task(subscriber.queue.get())
        finally:
            getter.cancel()
            self._hub.unsubscribe(subscriber)


def event_routes(
    auth: Authenticator, hub: EventHub, devices: SqliteDeviceStore, sleep: Sleep
) -> list[Route]:
    """`GET /events`: the event stream for one paired device or client."""
    return _Events(auth, hub, devices, sleep).routes()
