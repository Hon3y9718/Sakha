"""Pairing a browser, the cookie session, and sign out."""

from __future__ import annotations

import logging
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.core.devices import DeviceKind, DeviceStoreError
from agentos.core.logctx import log_event
from agentos.core.task import Sender
from agentos.server.auth import ApiAudit, Authenticator, address_of
from agentos.store.devices import Device, SqliteDeviceStore
from agentos.web.app import notice_tone, redirect
from agentos.web.guard import FormTokens, check_post, log_refusal, read_form
from agentos.web.render import render
from agentos.web.shell import Look, Shell, character

COOKIE = "agentos_session"
CODE_BODY_LIMIT = 1024  # all a code and a token need, as for the API's pairing
_PAIRING_FORM = "pairing"  # what the pairing form's token is made from: there is no cookie yet
_COOKIE_LIFETIME = 400 * 24 * 3600  # the longest a browser keeps one; it ends by revoking

_SESSION_ENDED = "Your session ended. Pair this browser again to continue."

_events = logging.getLogger("agentos.events")


class Sessions:
    """Who a browser is: the device its cookie holds, if that device is still paired."""

    def __init__(
        self,
        devices: SqliteDeviceStore,
        auth: Authenticator,
        audit: ApiAudit,
        shell: Shell,
        public: bool,
    ) -> None:
        self._devices = devices
        self._auth = auth
        self._audit = audit
        self.shell = shell
        self._public = public
        self.tokens = FormTokens()
        self.needs_key: Callable[[], bool] = lambda: (
            False
        )  # the server sets this when it has a key store

    def forget(self, response: Response) -> None:
        """Tells the browser to drop its session cookie."""
        response.delete_cookie(
            COOKIE, path="/", secure=self._public, httponly=True, samesite="strict"
        )

    def device(self, request: Request) -> Device | None:
        """The paired `device`-kind device this request's cookie holds; a client never is one."""
        cookie = request.cookies.get(COOKIE)
        device = self._devices.lookup(cookie) if cookie else None
        return device if device is not None and device.kind is DeviceKind.DEVICE else None

    def routes(self) -> list[Route]:
        """The home page, `POST /session`, and sign out (a confirm view, then a POST)."""
        return [
            Route("/", self._home),
            Route("/session", self._pair, methods=["POST"]),
            Route("/signout", self._confirm_sign_out, methods=["GET"]),
            Route("/signout", self._sign_out, methods=["POST"]),
        ]

    def _pairing_page(self, notice: str = "", status: int = 200) -> Response:
        form_token = self.tokens.issue(_PAIRING_FORM)
        body = render("pairing", tone=notice_tone(status), notice=notice, form_token=form_token)
        return self.shell.page(None, "Pair this browser", "pairing", body, status)

    async def _home(self, request: Request) -> Response:
        device = self.device(request)
        if device is None:
            ended = COOKIE in request.cookies
            response = self._pairing_page(_SESSION_ENDED if ended else "")
            if ended:
                self.forget(response)
            return response
        if self.needs_key():
            return redirect("/first-run")
        return self.chat_page(device, request, "home")

    async def entered(self, request: Request) -> tuple[Device, dict[str, str]] | Response:
        """The device and form of a POST that may go on, else the refusal to send."""
        form = await read_form(request)
        if (device := self.device(request)) is None:
            address = address_of(request)
            log_event(_events, "web_refused", logging.WARNING, address=address, reason="session")
            return Response(status_code=403)
        cookie = request.cookies[COOKIE]
        if (refusal := check_post(request, form, self.tokens.issue(cookie))) is not None:
            return refusal
        return device, form

    def chat_page(self, device: Device, request: Request, name: str) -> Response:
        """The chat's empty state; `?text=` only fills the box, it never sends anything."""
        body = render(
            "chat",
            character=character(Look.of(device), bob=True),
            text=request.query_params.get("text", ""),
            form_token=self.tokens.issue(request.cookies[COOKIE]),
        )
        return self.shell.page(device, "Home", name, body)

    def device_names(self) -> list[str]:
        """The names of the paired devices, oldest first."""
        return [device.name for device in self._devices.list_devices()]

    async def _confirm_sign_out(self, request: Request) -> Response:
        if (device := self.device(request)) is None:
            return Response(status_code=303, headers={"Location": "/", "Cache-Control": "no-store"})
        token = self.tokens.issue(request.cookies[COOKIE])
        return self.shell.page(device, "Sign out", "signout", render("sign_out", form_token=token))

    async def _pair(self, request: Request) -> Response:
        form = await read_form(request, CODE_BODY_LIMIT)
        if (refusal := check_post(request, form, self.tokens.issue(_PAIRING_FORM))) is not None:
            return refusal
        address = address_of(request)
        if (refused := await self._auth.admit(address)) is not None:
            log_refusal(address, "rate_limit")
            response = self._pairing_page("Too many wrong codes. Try again in a while.", 429)
            response.headers["Retry-After"] = refused.headers["Retry-After"]
            return response
        try:
            paired = self._devices.redeem_code(
                form.get("code", "").strip().upper(), DeviceKind.DEVICE
            )
        except DeviceStoreError:
            return self._pairing_page("A device with that name is already paired.", 409)
        if paired is None:
            self._auth.failed(address, "web_pairing_failed")
            return self._pairing_page("That code did not work. Ask for a new one.", 401)
        self._audit.record(
            Sender(paired.name, paired.kind), "device_paired", None, {"channel": "web"}
        )
        response = Response(status_code=303, headers={"Location": "/", "Cache-Control": "no-store"})
        response.set_cookie(
            COOKIE,
            paired.token,
            max_age=_COOKIE_LIFETIME,
            path="/",
            secure=self._public or request.url.scheme == "https",
            httponly=True,
            samesite="strict",
        )
        return response

    async def _sign_out(self, request: Request) -> Response:
        form = await read_form(request)
        device = self.device(request)
        if device is None:
            address = address_of(request)
            log_event(_events, "web_refused", logging.WARNING, address=address, reason="session")
            return Response(status_code=403)
        if (
            refusal := check_post(request, form, self.tokens.issue(request.cookies[COOKIE]))
        ) is not None:
            return refusal
        self._devices.revoke(device.name)
        self._audit.record(
            Sender(device.name, device.kind), "device_signed_out", None, {"channel": "web"}
        )
        response = Response(status_code=303, headers={"Location": "/", "Cache-Control": "no-store"})
        self.forget(response)
        return response
