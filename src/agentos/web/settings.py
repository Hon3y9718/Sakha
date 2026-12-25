"""The look and assistant settings pages: each device keeps its own, saved by a plain form."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.core.devices import (
    CHARACTERS,
    LAYOUTS,
    MODES,
    THEMES,
    DeviceSettingError,
    assistant_name,
    one_of,
)
from agentos.core.jsonvalue import JsonValue
from agentos.core.logctx import log_event
from agentos.core.task import Sender
from agentos.server.auth import ApiAudit, address_of
from agentos.store.devices import Device, SqliteDeviceStore
from agentos.web.app import notice_tone
from agentos.web.guard import check_post, read_form
from agentos.web.render import Fragment, join, render
from agentos.web.session import COOKIE, Sessions

_events = logging.getLogger("agentos.events")
_LOOK = "/settings/theme"
_ASSISTANT = "/settings/assistant"
_NO_CHARACTER = "No character"


def _redirect(path: str) -> Response:
    return Response(status_code=303, headers={"Location": path, "Cache-Control": "no-store"})


def _choices(field: str, faces: Mapping[str, Fragment | str], current: str) -> Fragment:
    return join(
        render(
            "choice",
            field=field,
            value=value,
            checked=" checked" if value == current else "",
            face=face,
        )
        for value, face in faces.items()
    )


def _look_values(form: Mapping[str, str]) -> dict[str, str]:
    return {
        "theme": one_of("theme", form.get("theme", ""), THEMES),
        "mode": one_of("mode", form.get("mode", ""), MODES),
        "layout": one_of("layout", form.get("layout", ""), LAYOUTS),
    }


def _assistant_values(form: Mapping[str, str]) -> dict[str, str]:
    return {
        "assistant_name": assistant_name(form.get("assistant_name", "")),
        "character": one_of("character", form.get("character", ""), CHARACTERS),
    }


class SettingsPages:
    """`/settings/theme` and `/settings/assistant`: a form each, and the POST that saves it."""

    def __init__(self, sessions: Sessions, devices: SqliteDeviceStore, audit: ApiAudit) -> None:
        self._sessions = sessions
        self._devices = devices
        self._audit = audit

    def routes(self) -> list[Route]:
        return [
            Route(_LOOK, self._look_form, methods=["GET"]),
            Route(_LOOK, self._save_look, methods=["POST"]),
            Route(_ASSISTANT, self._assistant_form, methods=["GET"]),
            Route(_ASSISTANT, self._save_assistant, methods=["POST"]),
        ]

    def _look_page(self, request: Request, device: Device, notice: str, status: int) -> Response:
        body = render(
            "settings_theme",
            tone=notice_tone(status),
            notice=notice,
            themes=_choices(
                "theme",
                {t: render("swatch", name=t, label=t.capitalize()) for t in THEMES},
                device.theme,
            ),
            modes=_choices(
                "mode", {"system": "System", "light": "Light", "dark": "Dark"}, device.mode
            ),
            layouts=_choices("layout", {"sidebar": "Sidebar", "rail": "Rail"}, device.layout),
            form_token=self._sessions.tokens.issue(request.cookies[COOKIE]),
        )
        return self._sessions.shell.page(device, "Theme", "theme", body, status)

    def _assistant_page(
        self, request: Request, device: Device, notice: str, status: int
    ) -> Response:
        faces: dict[str, Fragment | str] = {
            "clay": render("character_face"),
            "none": _NO_CHARACTER,
        }
        body = render(
            "settings_assistant",
            tone=notice_tone(status),
            notice=notice,
            name=device.assistant_name,
            characters=_choices("character", faces, device.character),
            form_token=self._sessions.tokens.issue(request.cookies[COOKIE]),
        )
        return self._sessions.shell.page(device, "Assistant", "assistant", body, status)

    async def _look_form(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        return self._look_page(request, device, "", 200)

    async def _assistant_form(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return _redirect("/")
        return self._assistant_page(request, device, "", 200)

    async def _entered(self, request: Request) -> tuple[Device, dict[str, str]] | Response:
        """The device and form of a POST that may go on, else the refusal to send."""
        form = await read_form(request)
        if (device := self._sessions.device(request)) is None:
            address = address_of(request)
            log_event(_events, "web_refused", logging.WARNING, address=address, reason="session")
            return Response(status_code=403)
        cookie = request.cookies[COOKIE]
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return refusal
        return device, form

    def _audited(self, device: Device, values: Mapping[str, str]) -> None:
        changed: dict[str, JsonValue] = {k: v for k, v in values.items() if getattr(device, k) != v}
        self._audit.record(
            Sender(device.name, device.kind),
            "setting_changed",
            None,
            {"channel": "web", "changed": changed},
        )

    async def _save_look(self, request: Request) -> Response:
        if isinstance(entered := await self._entered(request), Response):
            return entered
        device, form = entered
        try:
            values = _look_values(form)
        except DeviceSettingError as error:
            return self._look_page(request, device, f"Nothing was saved: {error}.", 400)
        self._audited(device, values)
        self._devices.set_look(device.name, values["theme"], values["mode"], values["layout"])
        return _redirect(_LOOK)

    async def _save_assistant(self, request: Request) -> Response:
        if isinstance(entered := await self._entered(request), Response):
            return entered
        device, form = entered
        try:
            values = _assistant_values(form)
        except DeviceSettingError as error:
            return self._assistant_page(request, device, f"Nothing was saved: {error}.", 400)
        self._audited(device, values)
        self._devices.set_assistant(device.name, values["assistant_name"], values["character"])
        return _redirect(_ASSISTANT)


def settings_routes(sessions: Sessions, devices: SqliteDeviceStore, audit: ApiAudit) -> list[Route]:
    """The routes of the look and assistant settings."""
    return SettingsPages(sessions, devices, audit).routes()
