"""Who is calling: the token check, the failure limiter, pairing, and the audit of API actions."""

from __future__ import annotations

import json
import logging
import math
import uuid
from collections.abc import Awaitable, Callable
from typing import cast

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.audit import Actor, AuditEvent, AuditLog
from agentos.core.devices import DeviceKind, DeviceStoreError, FailureLimiter
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.logctx import log_event
from agentos.core.task import Sender
from agentos.core.time import Clock
from agentos.store.devices import SqliteDeviceStore

PAIRING_BODY_LIMIT = 1024  # all a code needs, and all an unknown caller may make us read

_events = logging.getLogger("agentos.events")

type Sleep = Callable[[float], Awaitable[None]]
type Handler = Callable[[Request, Sender], Awaitable[Response]]


class ApiAudit:
    """Writes the audit events of API actions, with the device or client as the actor."""

    def __init__(self, audit: AuditLog, user: UserId, clock: Clock) -> None:
        self._audit = audit
        self._user = user
        self._clock = clock

    def record(self, sender: Sender, kind: str, task: TaskId | None, detail: JsonObject) -> None:
        """Appends one event, or raises `AuditError`; the action must not go on without it."""
        actor_kind = "device" if sender.kind is DeviceKind.DEVICE else "client"
        self._audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=self._clock.now(),
                user=self._user,
                task=task,
                actor=Actor(actor_kind, sender.name),
                kind=kind,
                outcome="ok",
                detail=detail,
            )
        )


class Authenticator:
    """Checks tokens and codes, slowing and then refusing an address that keeps failing."""

    def __init__(self, devices: SqliteDeviceStore, limiter: FailureLimiter, sleep: Sleep) -> None:
        self._devices = devices
        self._limiter = limiter
        self._sleep = sleep

    def required(self, handler: Handler) -> Callable[[Request], Awaitable[Response]]:
        """A route that runs `handler` only for a valid token; nothing of the body is read first."""

        async def route(request: Request) -> Response:
            address = address_of(request)
            if (refusal := await self.admit(address)) is not None:
                return refusal
            token = _bearer(request)
            device = self._devices.lookup(token) if token is not None else None
            if device is None:
                return self.failed(address, "auth_failed")
            return await handler(request, Sender(device.name, device.kind, device.id))

        return route

    def pairing_routes(self, audit: ApiAudit) -> list[Route]:
        """`POST /pair`: a one-time code for a token, shown once."""

        async def pair(request: Request) -> Response:
            address = address_of(request)
            if (refusal := await self.admit(address)) is not None:
                return refusal
            body = await read_limited(request, PAIRING_BODY_LIMIT)
            if body is None:
                return too_large()
            code = json_text(body, "code")
            if code is None:
                return bad_request("send a JSON object with a code")
            try:
                paired = self._devices.redeem_code(code)
            except DeviceStoreError:
                return JSONResponse({"error": "cannot pair this device"}, status_code=409)
            if paired is None:
                return self.failed(address, "pairing_failed")
            sender = Sender(paired.name, paired.kind)
            audit.record(sender, "device_paired", None, {"kind": paired.kind.value})
            return JSONResponse(
                {"name": paired.name, "kind": paired.kind.value, "token": paired.token},
                headers={"Cache-Control": "no-store"},
            )

        return [Route("/pair", pair, methods=["POST"])]

    async def admit(self, address: str) -> Response | None:
        """The 429 for an address that is refused for now; else waits as the limiter says."""
        verdict = self._limiter.check(address)
        if verdict.refused:
            seconds = math.ceil(verdict.retry_after_millis / 1000)
            return Response(status_code=429, headers={"Retry-After": str(seconds)})
        if verdict.delay_millis:
            await self._sleep(verdict.delay_millis / 1000)
        return None

    def failed(self, address: str, event: str) -> Response:
        """Counts a failure for `address`, logs `event`, and gives the empty 401."""
        self._limiter.record_failure(address)
        log_event(_events, event, logging.WARNING, address=address)
        return Response(status_code=401)  # the same, empty answer for every kind of failure


def address_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _bearer(request: Request) -> str | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" else None


async def read_limited(request: Request, limit: int) -> bytes | None:
    """The request body, or `None` once it is known to be over `limit` bytes."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


def json_text(body: bytes, field: str) -> str | None:
    """The text in `field` of a JSON object body, or `None` if it is not there."""
    try:
        parsed = cast("object", json.loads(body))
    except ValueError, RecursionError:
        return None
    if not isinstance(parsed, dict):
        return None
    value = cast("dict[str, object]", parsed).get(field)
    return value if isinstance(value, str) else None


def bad_request(why: str) -> Response:
    """A 400 that says what to fix."""
    return JSONResponse({"error": why}, status_code=400)


def too_large() -> Response:
    """A 413."""
    return JSONResponse({"error": "the request is too large"}, status_code=413)
