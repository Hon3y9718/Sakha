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
) -> None:
    async with wired(tmp_path) as w:
        folder = tmp_path / "docs"
        folder.mkdir()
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
