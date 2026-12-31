"""The first-run, Settings and Keys pages: plain forms over the same service the API uses."""

from __future__ import annotations

from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from agentos.cli.onboarding import key_question_lines, provider_name, welcome_lines
from agentos.cli.settingsvc import SettingsError, SettingsService, SettingView
from agentos.core.audit import Actor
from agentos.core.config import default_secret_name
from agentos.core.models import Provider
from agentos.core.settings import default_model, settable_names
from agentos.server.config import ConfigApi
from agentos.store.devices import Device
from agentos.web.app import notice_tone, redirect
from agentos.web.render import Fragment, join, layout_text, render
from agentos.web.session import COOKIE, Sessions

_FIRST_RUN = "first-run"
_BACK = {_FIRST_RUN: "/first-run", "keys": "/settings/keys"}
_DONE = {_FIRST_RUN: "/", "keys": "/settings/keys"}
_SENT = "/settings?sent=1"
_SENT_WORDS = "Sent. Approve it on the CLI, desktop or phone; nothing changes until you do."
_HOW = {
    "secret": "Set on the Keys page. It is never shown.",
    "widens": "",
}
_CONSOLE = "Change this on the console: edit the config file or run `agentos config set`."
_KEY_PROVIDERS = tuple(p for p in Provider if p is not Provider.OLLAMA)


def needs_key(service: SettingsService) -> bool:
    """True when no provider has a usable key and the model is not a local one."""
    try:
        view = service.read(Actor("user", "web"))
    except SettingsError:
        return False  # the pages that name the broken file are still reachable
    model = next((s.value for s in view.settings if s.name == "model"), "")
    return not any(view.keys.values()) and not model.strip('"').startswith(
        f"{Provider.OLLAMA.value}:"
    )


def _origin(form: dict[str, str]) -> str:
    """Which page a key form came from: the first-run page or the Keys page."""
    return _FIRST_RUN if form.get("from") == _FIRST_RUN else "keys"


def _actor(device: Device) -> Actor:
    return Actor("device", device.name)


class ConfigPages:
    """`/first-run`, `/settings` and `/settings/keys`, each page a form and the POST behind it."""

    def __init__(
        self,
        sessions: Sessions,
        service: SettingsService,
        api: ConfigApi,
        reload: Callable[[], None],
    ) -> None:
        self._sessions = sessions
        self._service = service
        self._api = api
        self._reload = reload

    def routes(self) -> list[Route]:
        return [
            Route("/first-run", self._first_run, methods=["GET"]),
            Route("/settings", self._settings, methods=["GET"]),
            Route("/settings", self._change, methods=["POST"]),
            Route("/settings/request", self._request, methods=["POST"]),
            Route("/settings/keys", self._keys, methods=["GET"]),
            Route("/settings/keys", self._begin, methods=["POST"]),
            Route("/settings/keys/confirm", self._confirm, methods=["POST"]),
        ]

    # Pages

    def _providers(self) -> Fragment:
        return join(
            render(
                "choice",
                field="provider",
                value=p.value,
                checked=" checked" if p is Provider.OPENAI else "",
                face=provider_name(p),
            )
            for p in _KEY_PROVIDERS
        )

    def _key_form(self, request: Request, origin: str) -> Fragment:
        return render(
            "key_form",
            providers=self._providers(),
            origin=origin,
            form_token=self._sessions.tokens.issue(request.cookies[COOKIE]),
        )

    def _first_run_page(
        self, request: Request, device: Device, notice: str, status: int
    ) -> Response:
        provider = Provider.OPENAI
        model = default_model(provider)
        welcome = layout_text("\n".join(welcome_lines(model, colour=False)))
        words = key_question_lines(
            provider, model, default_secret_name(provider), may_skip=True, colour=False
        )
        # the last line is the terminal's way of choosing another provider
        body = render(
            "first_run",
            tone=notice_tone(status),
            notice=notice,
            welcome=welcome,
            words=layout_text(
                "\n".join(words[1:-1]) + "\nTo use another provider, choose it below."
            ),
            form=self._key_form(request, _FIRST_RUN),
        )
        return self._sessions.shell.page(device, "Welcome", "account", body, status)

    def _keys_page(self, request: Request, device: Device, notice: str, status: int) -> Response:
        try:
            keys = self._service.read(_actor(device)).keys
        except SettingsError as error:
            return self._broken(device, "Keys", error)
        rows = join(
            render(
                "key_row",
                name=provider_name(p),
                state="set" if keys.get(p.value) else "not set",
            )
            for p in _KEY_PROVIDERS
        )
        body = render(
            "keys",
            tone=notice_tone(status),
            notice=notice,
            rows=rows,
            form=self._key_form(request, "keys"),
        )
        return self._sessions.shell.page(device, "Keys", "account", body, status)

    def _settings_page(
        self, request: Request, device: Device, notice: str, status: int
    ) -> Response:
        token = self._sessions.tokens.issue(request.cookies[COOKIE])
        try:
            view = self._service.read(_actor(device))
        except SettingsError as error:
            return self._broken(device, "Settings", error)
        rows = join(self._row(s, token) for s in view.settings)
        body = render("config_settings", tone=notice_tone(status), notice=notice, rows=rows)
        return self._sessions.shell.page(device, "Settings", "account", body, status)

    def _broken(self, device: Device, title: str, error: SettingsError) -> Response:
        """A page that is only the plain sentence about the config file that cannot be read."""
        body = render("config_settings", tone=notice_tone(400), notice=f"{error}.", rows=join([]))
        return self._sessions.shell.page(device, title, "account", body, 400)

    def _row(self, setting: SettingView, token: str) -> Fragment:
        if setting.name in settable_names():
            control = self._edit("/settings", setting, token, "Save")
        elif setting.tier == "widens":
            control = self._edit("/settings/request", setting, token, "Ask for approval")
        else:
            control = render("config_note", how=_HOW.get(setting.tier) or _CONSOLE)
        return render(
            "config_row",
            name=setting.name,
            description=setting.description,
            value=setting.value,
            default=setting.default,
            when="applies now" if setting.applies_now else "after restart",
            control=control,
        )

    @staticmethod
    def _edit(action: str, setting: SettingView, token: str, button: str) -> Fragment:
        shown = "" if setting.tier == "widens" else setting.value
        return render(
            "config_edit",
            action=action,
            name=setting.name,
            value=shown,
            button=button,
            form_token=token,
        )

    async def _first_run(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return redirect("/")
        if not needs_key(self._service):
            return redirect("/")
        return self._first_run_page(request, device, "", 200)

    async def _settings(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return redirect("/")
        sent = _SENT_WORDS if request.query_params.get("sent") == "1" else ""
        return self._settings_page(request, device, sent, 200)

    async def _keys(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return redirect("/")
        return self._keys_page(request, device, "", 200)

    # Writes

    def _again(
        self, request: Request, device: Device, origin: str, notice: str, status: int
    ) -> Response:
        if origin == _FIRST_RUN:
            return self._first_run_page(request, device, notice, status)
        return self._keys_page(request, device, notice, status)

    async def _change(self, request: Request) -> Response:
        if isinstance(entered := await self._sessions.entered(request), Response):
            return entered
        device, form = entered
        try:
            now = self._service.set(_actor(device), form.get("name", ""), form.get("value", ""))
        except SettingsError as error:
            return self._settings_page(request, device, f"Nothing was saved: {error}.", 400)
        if now:
            self._reload()
        return redirect("/settings")

    async def _request(self, request: Request) -> Response:
        if isinstance(entered := await self._sessions.entered(request), Response):
            return entered
        device, form = entered
        try:
            self._api.submit(_actor(device), form.get("name", ""), form.get("value", ""))
        except SettingsError as error:
            return self._settings_page(request, device, f"Nothing was requested: {error}.", 400)
        return redirect(_SENT)

    async def _begin(self, request: Request) -> Response:
        if isinstance(entered := await self._sessions.entered(request), Response):
            return entered
        device, form = entered
        origin = _origin(form)
        try:
            ident = self._service.begin_key(
                _actor(device), form.get("provider", ""), form.get("key", "")
            )
        except SettingsError as error:
            return self._again(request, device, origin, f"Nothing was saved: {error}.", 400)
        body = render(
            "key_confirm",
            provider=provider_name(Provider(form["provider"])),
            confirmation=ident,
            origin=origin,
            back=_BACK[origin],
            form_token=self._sessions.tokens.issue(request.cookies[COOKIE]),
        )
        response = self._sessions.shell.page(device, "Keys", "account", body)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def _confirm(self, request: Request) -> Response:
        if isinstance(entered := await self._sessions.entered(request), Response):
            return entered
        device, form = entered
        origin = _origin(form)
        try:
            provider = self._service.confirm_key(_actor(device), form.get("confirmation", ""))
            self._service.ensure_first_config(Provider(provider))
        except SettingsError as error:
            return self._again(request, device, origin, f"Nothing was saved: {error}.", 400)
        self._reload()
        return redirect(_DONE[origin])


def config_pages(
    sessions: Sessions,
    service: SettingsService,
    api: ConfigApi,
    reload: Callable[[], None],
) -> list[Route]:
    """The routes of the first-run, Settings and Keys pages."""
    return ConfigPages(sessions, service, api, reload).routes()
