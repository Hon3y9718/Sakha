"""Settings and keys over the API: devices change them, clients only read plain settings."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from typing import cast

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.cli.settingsvc import PendingChange, SettingsError, SettingsService
from agentos.core.approval import ApprovalRequest
from agentos.core.audit import Actor
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, UserId
from agentos.core.logctx import log_event
from agentos.core.pending import PendingApprovals
from agentos.core.task import Sender
from agentos.server.auth import Authenticator, bad_request, read_limited, too_large

_events = logging.getLogger("agentos.events")


def _actor(sender: Sender) -> Actor:
    return Actor("device" if sender.kind is DeviceKind.DEVICE else "client", sender.name)


def _fields(body: bytes) -> dict[str, str] | None:
    """The string fields of a JSON object body, or `None` if it is anything else."""
    try:
        parsed = cast("object", json.loads(body))
    except ValueError, RecursionError:
        return None
    if not isinstance(parsed, dict):
        return None
    items = cast("dict[str, object]", parsed)
    return {k: v for k, v in items.items() if isinstance(v, str)}


class ConfigApi:
    """The config and key routes, and the approval request the web pages share."""

    def __init__(
        self,
        auth: Authenticator,
        service: SettingsService,
        pending: PendingApprovals,
        user: UserId,
        reload: Callable[[], None],
        timeout_secs: float,
        max_body: int,
    ) -> None:
        self._auth = auth
        self._service = service
        self._pending = pending
        self._user = user
        self._reload = reload
        self._timeout_secs = timeout_secs
        self._max_body = max_body
        self._begun: dict[str, str] = {}  # confirmation id -> provider it was begun for
        self._waiting: set[asyncio.Task[None]] = set()

    def routes(self) -> list[Route]:
        required = self._auth.required
        return [
            Route("/api/config", required(self.read), methods=["GET"]),
            Route("/api/config/requests", required(self.request), methods=["POST"]),
            Route("/api/config/{name}", required(self.change), methods=["PUT"]),
            Route("/api/keys/{provider}", required(self.begin), methods=["POST"]),
            Route("/api/keys/{provider}/confirm", required(self.confirm), methods=["POST"]),
        ]

    async def _body(self, request: Request, sender: Sender, *names: str) -> Response | list[str]:
        """The named fields of a device's request, or the refusal to send instead."""
        if sender.kind is not DeviceKind.DEVICE:
            return JSONResponse({"error": "only the user's own devices can change settings"}, 403)
        raw = await read_limited(request, self._max_body)
        if raw is None:
            return too_large()
        fields = _fields(raw)
        if fields is None or any(n not in fields for n in names):
            return bad_request("send a JSON object with " + " and ".join(names))
        return [fields[n] for n in names]

    async def read(self, _request: Request, sender: Sender) -> Response:
        view = self._service.read(_actor(sender))
        rows = [
            {
                "name": s.name,
                "value": s.value,
                "default": s.default,
                "source": s.source,
                "tier": s.tier,
                "applies_now": s.applies_now,
                "description": s.description,
            }
            for s in view.settings
        ]
        return JSONResponse({"settings": rows, "keys": view.keys})

    async def change(self, request: Request, sender: Sender) -> Response:
        got = await self._body(request, sender, "value")
        if isinstance(got, Response):
            return got
        try:
            now = self._service.set(_actor(sender), request.path_params["name"], got[0])
        except SettingsError as error:
            return bad_request(str(error))
        if now:
            self._reload()
        return JSONResponse({"applies_now": now, "restart_needed": not now})

    async def begin(self, request: Request, sender: Sender) -> Response:
        got = await self._body(request, sender, "key")
        if isinstance(got, Response):
            return got
        provider: str = request.path_params["provider"]
        try:
            ident = self._service.begin_key(_actor(sender), provider, got[0])
        except SettingsError as error:
            return bad_request(str(error))
        self._begun[ident] = provider
        return JSONResponse({"confirmation": ident}, headers={"Cache-Control": "no-store"})

    async def confirm(self, request: Request, sender: Sender) -> Response:
        got = await self._body(request, sender, "confirmation")
        if isinstance(got, Response):
            return got
        ident = got[0]
        if self._begun.get(ident) != request.path_params["provider"]:
            return bad_request("that confirmation is not valid for this provider")
        del self._begun[ident]
        try:
            provider = self._service.confirm_key(_actor(sender), ident)
        except SettingsError as error:
            return bad_request(str(error))
        self._reload()
        return JSONResponse({"provider": provider, "set": True})

    async def request(self, request: Request, sender: Sender) -> Response:
        got = await self._body(request, sender, "name", "value")
        if isinstance(got, Response):
            return got
        try:
            ident = self.submit(_actor(sender), got[0], got[1])
        except SettingsError as error:
            return bad_request(str(error))
        return JSONResponse({"id": str(ident), "status": "waiting for approval"}, 202)

    def submit(self, actor: Actor, name: str, value: str) -> uuid.UUID:
        """Puts a widening change to the user as an approval; it is applied only if approved."""
        change = self._service.request_widening(actor, name, value)
        self._service.record_request(change)
        ask = ApprovalRequest(
            id=uuid.uuid7(),
            task=TaskId.new(),
            user=self._user,
            tool="change_config",
            summary=change.text,
            reason="a device asked to widen what AgentOS may do",
            agent=actor.name,
        )
        task = asyncio.create_task(self._decide(ask, actor, change))
        self._waiting.add(task)
        task.add_done_callback(self._waiting.discard)
        return ask.id

    async def _decide(self, ask: ApprovalRequest, actor: Actor, change: PendingChange) -> None:
        try:
            async with asyncio.timeout(self._timeout_secs):
                decision = await self._pending.request(ask)
            self._service.apply_widening(change, decision)
        except TimeoutError:
            self._service.refuse_widening(change, "timed_out")
            return
        except asyncio.CancelledError:
            return
        except SettingsError as error:
            log_event(
                _events,
                "config_request_not_applied",
                logging.INFO,
                actor=actor.name,
                reason=escape_for_display(str(error)),
            )
            return
        self._reload()
