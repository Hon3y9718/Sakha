"""Acceptance tests for the per-device look and assistant settings pages (WRD 5, 14)."""

import logging
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.web.guard import WebSettings
from tests.server.harness import Server, serving
from tests.support.logs import capturing, data
from tests.web.test_session import HEADERS, form_token, paired_browser, with_cookie

pytestmark = pytest.mark.anyio

OPTIONS = {"web": WebSettings("127.0.0.1", 8765)}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
THEMES = ("concierge", "command", "studio", "midnight", "clear", "atelier", "grove", "signal")
MODES = ("system", "light", "dark")
LAYOUTS = ("sidebar", "rail")
LOOK = {"theme": "grove", "mode": "dark", "layout": "rail"}
ASSISTANT = {"assistant_name": "Muse", "character": "none"}
ODD = [
    "",
    "Grove",
    "GROVE",
    " grove",
    "grove ",
    "gro ve",
    "grove\n",
    "gr\x00ove",
    "grove\u202e",
    "gr\u200bove",
    "ninth",
    "grove" * 50,
]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Inputs(HTMLParser):
    """The inputs of a page's forms, with their type, name, value and checked state."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.inputs: list[dict[str, str | None]] = []
        self.spans: list[dict[str, str | None]] = []
        self.images: list[dict[str, str | None]] = []
        self.forms: list[dict[str, str | None]] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "input":
            self.inputs.append(values)
        elif tag == "span":
            self.spans.append(values)
        elif tag == "img":
            self.images.append(values)
        elif tag == "form":
            self.forms.append(values)

    def radios(self, name: str) -> dict[str | None, bool]:
        return {
            i["value"]: "checked" in i
            for i in self.inputs
            if i.get("type") == "radio" and i.get("name") == name
        }


def settings_of(server: Server, name: str = "laptop"):
    [device] = [d for d in server.devices.list_devices() if d.name == name]
    return device


async def page(server: Server, path: str, cookie: str | None) -> httpx.Response:
    return await server.request("GET", path, headers=with_cookie(cookie) if cookie else HEADERS)


async def save(
    server: Server,
    path: str,
    cookie: str,
    fields: dict[str, str],
    *,
    token: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    if token is None:
        token = form_token(await page(server, path, cookie), path)
    body = urlencode({**fields, "form_token": token})
    return await server.request(
        "POST",
        path,
        content=body.encode(),
        headers=headers or {**with_cookie(cookie), **FORM},
    )


def kept(server: Server, name: str = "laptop") -> tuple[str, ...]:
    d = settings_of(server, name)
    return (d.theme, d.mode, d.layout, d.assistant_name, d.character)


DEFAULTS = ("concierge", "system", "sidebar", "AgentOS", "clay")


async def test_wrd_5_the_theme_form_shows_every_option_with_the_current_ones_checked(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        first = Inputs((await page(server, "/settings/theme", cookie)).text)
        assert first.radios("theme") == {t: t == "concierge" for t in THEMES}
        assert first.radios("mode") == {"system": True, "light": False, "dark": False}
        assert first.radios("layout") == {"sidebar": True, "rail": False}
        server.devices.set_look("laptop", "signal", "dark", "rail")
        later = Inputs((await page(server, "/settings/theme", cookie)).text)
        assert later.radios("theme") == {t: t == "signal" for t in THEMES}
        assert later.radios("mode") == {"system": False, "light": False, "dark": True}
        assert later.radios("layout") == {"sidebar": False, "rail": True}


async def test_wrd_5_each_theme_has_a_decorative_swatch_and_its_name(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await page(server, "/settings/theme", cookie)
        found = Inputs(response.text)
        swatches = {
            s["class"]: s.get("aria-hidden") for s in found.spans if "sw" in (s.get("class") or "")
        }
        assert swatches == {f"sw sw-{t}": "true" for t in THEMES}
        for theme in THEMES:
            assert re.search(rf">\s*{theme.capitalize()}\s*<", response.text)


async def test_wrd_5_the_theme_form_posts_to_itself_with_a_token_and_no_file_input(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        found = Inputs((await page(server, "/settings/theme", cookie)).text)
        [form] = found.forms
        assert (form["action"], form["method"]) == ("/settings/theme", "post")
        assert "enctype" not in form
        assert not [i for i in found.inputs if i.get("type") == "file"]
        assert any(i.get("name") == "form_token" and i.get("value") for i in found.inputs)


async def test_wrd_14_the_assistant_form_shows_name_and_characters_with_current_values(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await page(server, "/settings/assistant", cookie)
        found = Inputs(response.text)
        [form] = found.forms
        assert (form["action"], form["method"]) == ("/settings/assistant", "post")
        assert not [i for i in found.inputs if i.get("type") == "file"]
        [name] = [i for i in found.inputs if i.get("name") == "assistant_name"]
        assert name["value"] == "AgentOS"
        assert found.radios("character") == {"clay": True, "none": False}
        assert any(
            i.get("src") == "/static/vendor/character/character-idle.svg" and i.get("alt") == ""
            for i in found.images
        )
        assert "No character" in response.text
        server.devices.set_assistant("laptop", "Muse", "none")
        later = Inputs((await page(server, "/settings/assistant", cookie)).text)
        assert [i["value"] for i in later.inputs if i.get("name") == "assistant_name"] == ["Muse"]
        assert later.radios("character") == {"clay": False, "none": True}


async def test_wrd_5_saving_the_look_changes_this_device_and_goes_back_to_the_form(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        done = await save(server, "/settings/theme", cookie, LOOK)
        assert (done.status_code, done.headers["location"]) == (303, "/settings/theme")
        assert kept(server) == ("grove", "dark", "rail", "AgentOS", "clay")


async def test_wrd_14_saving_the_assistant_changes_this_device_and_goes_back_to_the_form(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        done = await save(server, "/settings/assistant", cookie, ASSISTANT)
        assert (done.status_code, done.headers["location"]) == (303, "/settings/assistant")
        assert kept(server) == ("concierge", "system", "sidebar", "Muse", "none")


async def test_wrd_5_one_device_changing_its_settings_leaves_another_unchanged(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("phone")
        await save(server, "/settings/theme", cookie, LOOK)
        await save(server, "/settings/assistant", cookie, ASSISTANT)
        assert kept(server, "phone") == DEFAULTS


async def test_wrd_5_a_save_is_audited_with_the_device_and_what_changed(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        await save(server, "/settings/theme", cookie, {**LOOK, "mode": "system"})
        await save(server, "/settings/assistant", cookie, ASSISTANT)
        events = [e for e in server.runtime.audit.without_task() if e.kind.startswith("setting")]
        assert len(events) == 2
        look, assistant = events
        for event in events:
            assert (event.actor.name, event.actor.kind, event.outcome) == ("laptop", "device", "ok")
            assert event.detail["channel"] == "web"
            assert cookie not in str(event)
        assert look.detail["changed"] == {"theme": "grove", "layout": "rail"}
        assert assistant.detail["changed"] == {"assistant_name": "Muse", "character": "none"}


@pytest.mark.parametrize("path", ["/settings/theme", "/settings/assistant"])
async def test_wrd_5_without_a_session_a_get_goes_home_and_a_post_is_refused(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        token = form_token(await page(server, path, cookie), path)
        fields = LOOK if "theme" in path else ASSISTANT
        got = await page(server, path, None)
        assert (got.status_code, got.headers["location"]) == (303, "/")
        for headers in (HEADERS, with_cookie("not-a-session")):
            sent = await server.request(
                "POST",
                path,
                content=urlencode({**fields, "form_token": token}).encode(),
                headers={**headers, **FORM},
            )
            assert sent.status_code == 403
        assert kept(server) == DEFAULTS
        assert not [e for e in server.runtime.audit.without_task() if e.kind.startswith("setting")]


@pytest.mark.parametrize("path", ["/settings/theme", "/settings/assistant"])
async def test_wrd_5_a_post_without_the_form_token_or_the_origin_changes_nothing(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        fields = LOOK if "theme" in path else ASSISTANT
        wrong = await save(server, path, cookie, fields, token="0" * 64)
        elsewhere = await save(
            server,
            path,
            cookie,
            fields,
            headers={**with_cookie(cookie), **FORM, "Origin": "http://evil.example"},
        )
        assert (wrong.status_code, elsewhere.status_code) == (403, 403)
        assert kept(server) == DEFAULTS


@pytest.mark.parametrize("field", ["theme", "mode", "layout"])
@pytest.mark.parametrize("bad", ODD)
async def test_wrd_5_an_odd_value_gets_400_and_nothing_is_saved(
    tmp_path: Path, field: str, bad: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await save(server, "/settings/theme", cookie, {**LOOK, field: bad})
        assert response.status_code == 400
        assert response.text
        assert kept(server) == DEFAULTS
        assert not [e for e in server.runtime.audit.without_task() if e.kind.startswith("setting")]


async def test_wrd_5_a_missing_field_gets_400_and_nothing_is_saved(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        for missing in ("theme", "mode", "layout"):
            fields = {k: v for k, v in LOOK.items() if k != missing}
            assert (await save(server, "/settings/theme", cookie, fields)).status_code == 400
        assert kept(server) == DEFAULTS


@given(st.text(max_size=60))
@settings(max_examples=40, deadline=None)
def test_wrd_5_the_theme_post_accepts_exactly_the_allowed_names(text: str) -> None:
    import anyio

    async def attempt() -> None:
        with tempfile.TemporaryDirectory() as d:
            async with serving(Path(d), options=OPTIONS) as server:
                cookie = await paired_browser(server)
                response = await save(server, "/settings/theme", cookie, {**LOOK, "theme": text})
                if text in THEMES:
                    assert response.status_code == 303
                    assert kept(server)[0] == text
                else:
                    assert response.status_code == 400
                    assert kept(server) == DEFAULTS

    anyio.run(attempt)


@given(st.text(max_size=60), st.sampled_from(["clay", "none"]))
@settings(max_examples=40, deadline=None)
def test_wrd_14_the_assistant_post_accepts_exactly_a_clean_name(text: str, character: str) -> None:
    import anyio

    clean = 1 <= len(text) <= 40 and text == text.strip() and text.isprintable()

    async def attempt() -> None:
        with tempfile.TemporaryDirectory() as d:
            async with serving(Path(d), options=OPTIONS) as server:
                cookie = await paired_browser(server)
                fields = {"assistant_name": text, "character": character}
                response = await save(server, "/settings/assistant", cookie, fields)
                if clean:
                    assert response.status_code == 303
                    assert kept(server)[3:] == (text, character)
                else:
                    assert response.status_code == 400
                    assert kept(server) == DEFAULTS

    anyio.run(attempt)


@pytest.mark.parametrize("bad", ["", "Clay", "none ", "robot", "clay\n", "x" * 100])
async def test_wrd_14_an_odd_character_gets_400_and_nothing_is_saved(
    tmp_path: Path, bad: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await save(
            server, "/settings/assistant", cookie, {**ASSISTANT, "character": bad}
        )
        assert response.status_code == 400
        assert kept(server) == DEFAULTS


async def test_wrd_14_a_name_of_41_characters_or_with_hidden_ones_is_refused(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        for name in ("a" * 41, " Muse", "Muse ", "Mu\u202ese", "Mu\x07se", "Mu\u200bse", ""):
            fields = {**ASSISTANT, "assistant_name": name}
            assert (await save(server, "/settings/assistant", cookie, fields)).status_code == 400
        assert kept(server) == DEFAULTS
        ok = {**ASSISTANT, "assistant_name": "a" * 40}
        assert (await save(server, "/settings/assistant", cookie, ok)).status_code == 303


async def test_wrd_5_a_refused_post_without_a_session_is_logged_with_the_address(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        with capturing() as logs:
            refused = await server.request(
                "POST",
                "/settings/theme",
                content=urlencode({**LOOK, "form_token": "x"}).encode(),
                headers={**HEADERS, **FORM},
                address="10.0.0.9",
            )
        assert refused.status_code == 403
        [record] = logs.named("web_refused")
        assert data(record) == {"address": "10.0.0.9", "reason": "session"}
        assert record.levelno == logging.WARNING


async def test_wrd_5_the_forms_use_plain_words_are_titled_and_never_cached(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        look = await page(server, "/settings/theme", cookie)
        assistant = await page(server, "/settings/assistant", cookie)
        for word in ("System", "Light", "Dark", "Sidebar", "Rail", "Save"):
            assert f" {word}<" in look.text or f">{word}<" in look.text
        assert "<title>Theme - AgentOS</title>" in look.text
        assert "<title>Assistant - AgentOS</title>" in assistant.text
        done = await save(server, "/settings/theme", cookie, LOOK)
        for response in (look, assistant, done):
            assert response.headers["cache-control"] == "no-store"
        assert "Nothing was saved" not in look.text


async def test_wrd_5_a_refused_save_tells_the_user_and_shows_the_stored_values(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        server.devices.set_look("laptop", "signal", "light", "rail")
        response = await save(server, "/settings/theme", cookie, {**LOOK, "theme": "ninth"})
        assert response.status_code == 400
        assert "Nothing was saved" in response.text
        assert Inputs(response.text).radios("theme")["signal"] is True


class Root(HTMLParser):
    """The `html` element's attributes, the layout class of the shell and any character span."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.html: dict[str, str | None] = {}
        self.classes: list[str] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "html":
            self.html = values
        self.classes += (values.get("class") or "").split()


SIGNED_IN_PAGES = ["/", "/devices", "/status", "/history", "/logs", "/settings/theme"]


@pytest.mark.parametrize("path", SIGNED_IN_PAGES)
async def test_wrd_5_every_signed_in_page_carries_the_devices_saved_look(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        server.devices.set_look("laptop", "grove", "dark", "rail")
        server.devices.set_assistant("laptop", "Muse", "none")
        shown = Root((await page(server, path, cookie)).text)
        assert (shown.html["data-theme"], shown.html["data-mode"]) == ("grove", "dark")
        assert "rail" in shown.classes
        assert "char" not in shown.classes
        assert "Muse" in (await page(server, path, cookie)).text


async def test_wrd_5_a_new_device_pages_use_the_defaults_and_the_character(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        shown = Root((await page(server, "/devices", cookie)).text)
        assert (shown.html["data-theme"], shown.html["data-mode"]) == ("concierge", "system")
        assert "rail" not in shown.classes
        assert "char" in shown.classes


async def test_wrd_5_the_look_comes_from_the_device_never_from_the_request(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        shown = Root((await page(server, "/devices?theme=grove&mode=dark", cookie)).text)
        assert (shown.html["data-theme"], shown.html["data-mode"]) == ("concierge", "system")


async def test_wrd_5_one_device_changing_its_look_does_not_change_anothers_pages(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server, "laptop")
        await save(server, "/settings/theme", cookie, LOOK)
        other = server.pair_directly("phone")
        shown = Root((await page(server, "/devices", other)).text)
        assert shown.html["data-theme"] == "concierge"
        mine = Root((await page(server, "/devices", cookie)).text)
        assert mine.html["data-theme"] == "grove"


async def test_wrd_5_a_saved_look_shows_on_the_next_page_view(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        done = await save(server, "/settings/theme", cookie, LOOK)
        shown = Root((await page(server, done.headers["location"], cookie)).text)
        assert (shown.html["data-theme"], shown.html["data-mode"]) == ("grove", "dark")


@pytest.mark.parametrize(
    ("path", "name"), [("/settings/theme", "theme"), ("/settings/assistant", "assistant")]
)
async def test_wrd_5_a_settings_form_is_a_plain_page_in_the_signed_in_shell(
    tmp_path: Path, path: str, name: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await page(server, path, cookie)
        assert response.status_code == 200
        assert '<p class="notice"></p>' in response.text
        assert f'<body data-page="{name}">' in response.text
        assert re.findall(r'<a href="([^"]+)" aria-current="page">', response.text) == [path]
        for radio in (i for i in Inputs(response.text).inputs if i.get("type") == "radio"):
            assert set(radio) <= {"type", "name", "value", "checked"}


@pytest.mark.parametrize("missing", ["assistant_name", "character"])
async def test_wrd_14_a_missing_assistant_field_gets_400_and_nothing_is_saved(
    tmp_path: Path, missing: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        fields = {k: v for k, v in ASSISTANT.items() if k != missing}
        assert (await save(server, "/settings/assistant", cookie, fields)).status_code == 400
        assert kept(server) == DEFAULTS
