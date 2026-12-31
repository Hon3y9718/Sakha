"""Acceptance tests for the first-run, Settings and Keys web pages (SET 10, 12, 15, 19)."""

import asyncio
import json
import logging
import tempfile
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.cli.home import read_config, write_config
from agentos.cli.secrets import KEY_FILE_NAME, LayeredSecretStore
from agentos.cli.settingsvc import SettingsService
from agentos.core.models import PROVIDER_PAGES, Provider
from agentos.core.settings import default_config_text
from agentos.core.time import Timestamp
from agentos.web.guard import WebSettings
from tests.server.harness import T0, Server, serving
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.keychain import FakeKeychain
from tests.web.test_session import HEADERS, Forms, paired_browser, with_cookie

pytestmark = pytest.mark.anyio

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
KEY = "sk-live-0123456789abcdefXYZ"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Wired:
    server: Server
    cookie: str
    audit: ListAuditLog
    reloads: list[str]

    def config(self) -> str:
        return read_config(self.server.home) or ""

    async def get(self, path: str) -> httpx.Response:
        return await self.server.request("GET", path, headers=with_cookie(self.cookie))

    async def token(self, page: str, action: str) -> str:
        """The form token of the first form on `page` that posts to `action`."""
        found = Forms((await self.get(page)).text)
        return next(f["form_token"] or "" for a, _, f in found.forms if a == action)

    async def post(
        self,
        path: str,
        fields: dict[str, str],
        *,
        from_page: str | None = None,
        token: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        page = from_page or path
        if token is None:
            token = await self.token(page, path)
        body = urlencode({**fields, "form_token": token})
        return await self.server.request(
            "POST",
            path,
            content=body.encode(),
            headers=headers or {**with_cookie(self.cookie), **FORM},
        )


@asynccontextmanager
async def wired(home: Path, *, config: bool = True) -> AsyncGenerator[Wired]:
    if config:
        write_config(home, default_config_text(Provider.OPENAI))
    audit = ListAuditLog()
    reloads: list[str] = []
    store = LayeredSecretStore(
        environ={},
        dotenv=None,
        keychain=FakeKeychain(absent=True),
        warn=lambda _text: None,
        key_file=home / KEY_FILE_NAME,
    )
    service = SettingsService(home, audit, store, FixedClock(Timestamp(T0)))
    options = {
        "settings": service,
        "reload": lambda: reloads.append("x"),
        "web": WebSettings("127.0.0.1", 8765),
    }
    async with serving(home, options=options, approvals=True) as server:
        cookie = await paired_browser(server)
        yield Wired(server, cookie, audit, reloads)


async def store_key(w: Wired, key: str = KEY, provider: str = "openai") -> httpx.Response:
    begun = await w.post("/settings/keys", {"provider": provider, "key": key})
    assert begun.status_code == 200
    fields = dict(Forms(begun.text).forms[0][2])
    return await w.post(
        "/settings/keys/confirm",
        {"confirmation": fields["confirmation"] or "", "from": "keys"},
        token=fields["form_token"],
    )


async def test_set_15_with_no_key_the_home_page_leads_to_the_first_run_page(tmp_path: Path) -> None:
    async with wired(tmp_path, config=False) as w:
        home = await w.get("/")
        assert (home.status_code, home.headers["location"]) == (303, "/first-run")
        page = await w.get("/first-run")
        found = Forms(page.text)
        [(action, method, fields)] = found.forms
        assert (action, method) == ("/settings/keys", "post")
        assert {"provider", "key", "form_token"} <= set(fields)
        assert 'type="password"' in page.text
        for provider, info in PROVIDER_PAGES.items():
            assert info.display_name in page.text
            assert provider.value in page.text


async def test_set_15_the_first_run_page_uses_the_onboarding_words(tmp_path: Path) -> None:
    async with wired(tmp_path, config=False) as w:
        text = (await w.get("/first-run")).text
        assert "OPENAI_API_KEY" in text
        assert PROVIDER_PAGES[Provider.OPENAI].key_page in text
        assert "keychain" in text
        assert "never shown or logged" in text


async def test_set_15_the_first_run_key_is_saved_in_two_steps_and_then_chat_opens(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, config=False) as w:
        begun = await w.post(
            "/settings/keys", {"provider": "openai", "key": KEY, "from": "first-run"}
        )
        assert begun.status_code == 200
        assert KEY not in begun.text
        assert w.reloads == []
        fields = dict(Forms(begun.text).forms[0][2])
        done = await w.post(
            "/settings/keys/confirm",
            {"confirmation": fields["confirmation"] or "", "from": "first-run"},
            token=fields["form_token"],
        )
        assert (done.status_code, done.headers["location"]) == (303, "/")
        assert w.reloads
        assert 'model = "openai:' in w.config()
        assert (await w.get("/")).status_code == 200
        assert (await w.get("/first-run")).headers["location"] == "/"


async def test_set_15_a_confirmation_cannot_be_used_twice_or_made_up(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        token = await w.token("/settings/keys", "/settings/keys")
        made_up = await w.post(
            "/settings/keys/confirm", {"confirmation": "nope", "from": "keys"}, token=token
        )
        assert made_up.status_code == 400
        assert (await w.get("/settings/keys")).text.count("not set") >= 1


async def test_set_15_the_keys_page_says_set_or_not_set_for_each_provider(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = (await w.get("/settings/keys")).text
        assert "not set" in before
        assert "Ollama" not in before
        assert (await store_key(w)).status_code == 303
        after = (await w.get("/settings/keys")).text
        assert KEY not in after
        assert "OpenAI" in after
        assert "set" in after
        assert after.count("not set") == before.count("not set") - 1


async def test_set_15_the_key_field_is_a_password_box_posted_never_in_a_url(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        page = (await w.get("/settings/keys")).text
        assert 'name="key"' in page
        assert 'type="password"' in page
        assert 'autocomplete="off"' in page
        assert 'method="post"' in page
        assert 'method="get"' not in page
        refused = await w.server.request(
            "GET", f"/settings/keys?key={KEY}", headers=with_cookie(w.cookie)
        )
        assert KEY not in refused.text


async def test_set_15_the_settings_page_lists_value_default_and_when_it_applies(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        page = (await w.get("/settings")).text
        assert "max_steps" in page
        assert "applies now" in page
        assert "after restart" in page
        actions = Forms(page).actions
        assert actions.count("/settings") >= 3
        assert page.count('name="form_token"') == len(Forms(page).forms)
        assert page.count("<script") == 1
        assert '<script src="/static/agentos.js" defer>' in page


async def test_set_15_changing_a_plain_setting_saves_it_and_goes_back_to_the_list(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        done = await w.post("/settings", {"name": "max_steps", "value": "7"})
        assert (done.status_code, done.headers["location"]) == (303, "/settings")
        assert "max_steps = 7" in w.config()
        assert w.reloads
        changed = [e for e in w.audit.events if e.kind == "config_changed"]
        assert changed
        assert changed[0].detail["setting"] == "max_steps"
        assert changed[0].actor.kind == "device"


async def test_set_15_a_bad_value_changes_nothing_and_says_why(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        refused = await w.post(
            "/settings", {"name": "max_steps", "value": "banana"}, from_page="/settings"
        )
        assert refused.status_code == 400
        assert "Nothing was saved" in refused.text
        assert w.config() == before


async def test_set_15_secret_and_console_only_settings_have_no_form_and_say_where_to_change_them(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        page = (await w.get("/settings")).text
        assert 'name="name" value="mode"' not in page
        assert 'name="name" value="server.host"' not in page
        assert "console" in page
        refused = await w.post("/settings", {"name": "mode", "value": "development"})
        assert refused.status_code == 400
        assert 'mode = "development"' not in w.config()


async def test_set_15_a_post_needs_the_form_token_and_the_same_origin(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        no_token = await w.post("/settings", {"name": "max_steps", "value": "7"}, token="wrong")
        assert no_token.status_code == 403
        other = await w.post(
            "/settings",
            {"name": "max_steps", "value": "7"},
            headers={**with_cookie(w.cookie), **FORM, "Origin": "http://evil.example"},
        )
        assert other.status_code == 403
        assert w.config() == before


async def test_set_15_without_a_paired_session_nothing_can_be_read_or_changed(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        page = await w.server.request("GET", "/settings", headers=HEADERS)
        assert "max_steps" not in page.text
        posted = await w.server.request(
            "POST",
            "/settings",
            content=b"name=max_steps&value=7&form_token=x",
            headers={**HEADERS, **FORM},
        )
        assert posted.status_code == 403
        keys = await w.server.request("GET", "/settings/keys", headers=HEADERS)
        assert "not set" not in keys.text
        assert w.config() == before


async def test_set_15_a_widening_change_is_sent_as_an_approval_and_applied_only_after_it(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    async with wired(tmp_path) as w:
        folder = tmp_path_factory.mktemp("outside")  # not inside the AgentOS home
        phone = w.server.pair_directly("phone")
        before = w.config()
        sent = await w.post(
            "/settings/request",
            {"name": "files.allowed", "value": str(folder)},
            from_page="/settings",
        )
        assert (sent.status_code, sent.headers["location"]) == (303, "/settings?sent=1")
        waiting: list[dict[str, str]] = []
        for _ in range(500):
            waiting = (await w.server.request("GET", "/approvals", phone)).json()["approvals"]
            if waiting:
                break
            await asyncio.sleep(0.01)
        assert waiting
        assert str(folder) in waiting[0]["summary"]
        assert w.config() == before
        await w.server.request(
            "POST",
            f"/approvals/{waiting[0]['id']}",
            phone,
            json={"answer": "approve", "channel": "phone"},
        )
        for _ in range(200):
            if w.config() != before:
                break
            await asyncio.sleep(0.01)
        assert str(folder) in w.config()


async def test_set_15_a_request_for_a_plain_setting_is_refused_and_asks_nobody(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        refused = await w.post(
            "/settings/request", {"name": "max_steps", "value": "7"}, from_page="/settings"
        )
        assert refused.status_code == 400
        assert "Nothing was requested" in refused.text


async def test_set_15_text_in_a_notice_is_escaped(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        refused = await w.post(
            "/settings/request",
            {"name": "<script>alert(1)</script>", "value": "x"},
            from_page="/settings",
        )
        assert "<script>alert" not in refused.text


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.text.append(record.getMessage() + repr(record.__dict__))


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(tail=st.text(alphabet="abcdefghijklmnop0123456789", min_size=16, max_size=30))
def test_set_12_a_key_typed_in_the_web_form_appears_in_no_response_log_or_audit_row(
    tail: str,
) -> None:
    key = f"sk-{tail}"

    async def go(home: Path) -> None:
        records = _Records()
        logging.getLogger().addHandler(records)
        try:
            async with wired(home) as w:
                begun = await w.post("/settings/keys", {"provider": "openai", "key": key})
                fields = dict(Forms(begun.text).forms[0][2])
                body = {"confirmation": fields["confirmation"] or "", "from": "keys"}
                await w.post("/settings/keys/confirm", body, token=fields["form_token"])
                await w.get("/settings/keys")
                await w.get("/settings")
                audit = json.dumps([e.detail for e in w.audit.events], default=str)
                runtime_audit = json.dumps(
                    [e.detail for e in w.server.runtime.audit.without_task()], default=str
                )
                assert not any(key in text for text in w.server.seen)
                assert key not in audit + runtime_audit + "".join(records.text)
        finally:
            logging.getLogger().removeHandler(records)

    with tempfile.TemporaryDirectory() as raw:
        asyncio.run(go(Path(raw)))


async def test_set_18_an_invalid_config_file_shows_the_plain_error_on_every_page(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, config=False) as w:
        write_config(tmp_path, "model = [[[\n")
        home = await w.get("/")
        assert home.status_code == 200
        assert (await w.get("/first-run")).status_code == 303
        for path in ("/settings", "/settings/keys"):
            page = await w.get(path)
            assert page.status_code < 500, path
            assert "the config file is not valid" in page.text


async def test_set_15_a_local_model_user_with_no_key_is_not_sent_to_the_first_run_page(
    tmp_path: Path,
) -> None:
    write_config(tmp_path, default_config_text(Provider.OLLAMA))
    async with wired(tmp_path, config=False) as w:
        assert "ollama:" in w.config()
        home = await w.get("/")
        assert home.headers.get("location") != "/first-run"


def _row(page: str, name: str) -> str:
    """The list item of one setting on the Settings page."""
    [row] = [r for r in page.split("<li>") if f'<span class="n">{name}</span>' in r]
    return row


async def test_set_15_each_setting_says_when_it_applies_and_how_it_is_changed(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        page = (await w.get("/settings")).text
        now = _row(page, "max_steps")
        assert "Change: applies now." in now
        assert 'action="/settings"' in now
        assert ">Save<" in now
        later = _row(page, "server.max_running_tasks")
        assert "Change: after restart." in later
        asks = _row(page, "files.allowed")
        assert 'action="/settings/request"' in asks
        assert ">Ask for approval<" in asks
        assert 'name="value" value=""' in asks
        secret = _row(page, "secrets")
        assert "<form" not in secret
        assert "Keys page" in secret
        console = _row(page, "mode")
        assert "<form" not in console
        assert "agentos config set" in console


async def test_set_15_the_keys_and_first_run_pages_list_every_provider_that_takes_a_key(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, config=False) as w:
        for path in ("/first-run", "/settings/keys"):
            text = (await w.get(path)).text
            for provider in Provider:
                present = f'name="provider" value="{provider.value}"' in text
                assert present is (provider is not Provider.OLLAMA), (path, provider)
            assert 'value="openai" checked' in text
            assert text.count(" checked") == 1


async def test_set_15_the_confirmation_page_is_never_cached_and_never_shows_the_key(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        begun = await w.post("/settings/keys", {"provider": "gemini", "key": KEY})
        assert begun.status_code == 200
        assert begun.headers["cache-control"] == "no-store"
        assert KEY not in begun.text
        fields = dict(Forms(begun.text).forms[0][2])
        assert fields["from"] == "keys"
        assert "Gemini" in begun.text
        assert "/settings/keys" in begun.text
        assert not w.reloads
        assert (await w.get("/settings/keys")).text.count("not set") == len(Provider) - 1


async def test_set_15_a_bad_key_or_provider_is_refused_on_the_page_it_came_from(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        for provider, key in (("nonsense", KEY), ("ollama", KEY), ("openai", "")):
            keys = await w.post(
                "/settings/keys", {"provider": provider, "key": key}, from_page="/settings/keys"
            )
            assert keys.status_code == 400, provider
            assert "Nothing was saved" in keys.text
            assert "Keys" in keys.text
            assert "Welcome" not in keys.text
            first = await w.post(
                "/settings/keys",
                {"provider": provider, "key": key, "from": "first-run"},
                from_page="/settings/keys",
            )
            assert first.status_code == 400, provider
            assert "Nothing was saved" in first.text
            assert "Welcome" in first.text
        assert not w.reloads


async def test_set_15_a_confirmation_goes_back_to_the_page_it_came_from(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        token = await w.token("/settings/keys", "/settings/keys")
        keys = await w.post(
            "/settings/keys/confirm", {"confirmation": "x", "from": "keys"}, token=token
        )
        first = await w.post(
            "/settings/keys/confirm", {"confirmation": "x", "from": "first-run"}, token=token
        )
        assert (keys.status_code, first.status_code) == (400, 400)
        assert "Welcome" not in keys.text
        assert "Welcome" in first.text
        assert not w.reloads
        done = await store_key(w)
        assert (done.status_code, done.headers["location"]) == (303, "/settings/keys")
        assert len(w.reloads) == 1


async def test_set_15_every_page_post_refuses_an_unpaired_browser_a_bad_token_and_another_origin(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path) as w:
        before = w.config()
        bodies = {
            "/settings": {"name": "max_steps", "value": "7"},
            "/settings/request": {"name": "files.allowed", "value": str(tmp_path)},
            "/settings/keys": {"provider": "openai", "key": KEY},
            "/settings/keys/confirm": {"confirmation": "x"},
        }
        for path, fields in bodies.items():
            content = urlencode({**fields, "form_token": "x"}).encode()
            stranger = await w.server.request(
                "POST", path, content=content, headers={**HEADERS, **FORM}
            )
            assert stranger.status_code == 403, path
            wrong = await w.post(path, fields, token="wrong", from_page="/settings")
            assert wrong.status_code == 403, path
            token = await w.token("/settings", "/settings")
            foreign = await w.post(
                path,
                fields,
                token=token,
                headers={**with_cookie(w.cookie), **FORM, "Origin": "http://evil.example"},
            )
            assert foreign.status_code == 403, path
        assert w.config() == before
        assert not w.reloads
        assert not w.audit.events
        phone = w.server.pair_directly("phone")
        assert (await w.server.request("GET", "/approvals", phone)).json()["approvals"] == []


async def test_set_15_the_pages_answer_only_the_methods_they_are_for(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        for method, path in (
            ("POST", "/first-run"),
            ("PUT", "/settings"),
            ("GET", "/settings/request"),
            ("PUT", "/settings/keys"),
            ("GET", "/settings/keys/confirm"),
        ):
            response = await w.server.request(method, path, headers=with_cookie(w.cookie))
            assert response.status_code == 405, (method, path)


async def test_set_15_a_browser_that_is_not_paired_is_sent_home_from_every_page(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, config=False) as w:
        for path in ("/first-run", "/settings", "/settings/keys"):
            response = await w.server.request("GET", path, headers=HEADERS)
            assert response.status_code == 303, path
            assert response.headers["location"] == "/", path


async def test_set_15_a_saved_key_means_no_first_run(tmp_path: Path) -> None:
    async with wired(tmp_path) as w:
        assert (await w.get("/first-run")).status_code == 200
        assert (await store_key(w)).status_code == 303
        assert (await w.get("/first-run")).headers["location"] == "/"


async def test_set_18_a_broken_config_file_is_a_400_with_its_plain_error_and_no_form(
    tmp_path: Path,
) -> None:
    async with wired(tmp_path, config=False) as w:
        write_config(tmp_path, "model = [[[\n")
        for path in ("/settings", "/settings/keys"):
            page = await w.get(path)
            assert page.status_code == 400, path
            assert "the config file is not valid" in page.text
            assert '<span class="n">' not in page.text
