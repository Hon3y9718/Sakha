"""Acceptance tests for pairing, the cookie session and sign out (WEB 3, 4, 5, 6, 23)."""

import logging
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

from agentos.core.devices import DeviceKind
from agentos.web.guard import WebSettings
from tests.server.harness import Server, serving
from tests.support.logs import capturing, data

pytestmark = pytest.mark.anyio

OPTIONS = {"web": WebSettings("127.0.0.1", 8765)}
ORIGIN = "http://127.0.0.1:8765"
HOST = {"Host": "127.0.0.1:8765"}
HEADERS = {**HOST, "Origin": ORIGIN}
COOKIE = "agentos_session"
TEN_MINUTES = 10 * 60 * 1000


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Forms(HTMLParser):
    """The forms of a page (where they post, their fields and values) and its text."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.forms: list[tuple[str | None, str | None, dict[str | None, str | None]]] = []
        self.text: list[str] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self.forms.append((values.get("action"), values.get("method"), {}))
        if tag == "input" and self.forms:
            self.forms[-1][2][values.get("name")] = values.get("value")

    def handle_data(self, data: str) -> None:
        self.text.append(data)

    @property
    def actions(self) -> list[str | None]:
        return [action for action, _, _ in self.forms]


def form_token(page: httpx.Response, action: str) -> str:
    [fields] = [f for a, _, f in Forms(page.text).forms if a == action]
    token = fields["form_token"]
    assert token
    return token


async def pairing_page(server: Server, address: str | None = None) -> httpx.Response:
    return await server.request("GET", "/", headers=HEADERS, address=address)


async def pair(
    server: Server,
    code: str,
    *,
    address: str | None = None,
    headers: dict[str, str] | None = None,
    scheme: str = "http",
) -> httpx.Response:
    token = form_token(await pairing_page(server), "/session")
    body = f"code={code}&form_token={token}".encode()
    return await server.request(
        "POST",
        "/session",
        content=body,
        headers={**(headers or HEADERS), "Content-Type": "application/x-www-form-urlencoded"},
        address=address,
        scheme=scheme,
    )


def session_of(response: httpx.Response) -> str:
    cookie = response.cookies.get(COOKIE)
    assert cookie
    return cookie


async def paired_browser(server: Server, name: str = "laptop") -> str:
    """Pairs through the real pairing page and returns the cookie value."""
    response = await pair(server, server.devices.create_pairing_code(name, DeviceKind.DEVICE))
    assert response.status_code == 303
    return session_of(response)


def with_cookie(cookie: str) -> dict[str, str]:
    return {**HEADERS, "Cookie": f"{COOKIE}={cookie}"}


async def sign_out(server: Server, cookie: str, headers: dict[str, str] | None = None):
    confirm = await server.request("GET", "/signout", headers=with_cookie(cookie))
    token = form_token(confirm, "/signout")
    return await server.request(
        "POST",
        "/signout",
        content=f"form_token={token}".encode(),
        headers={
            **(headers or with_cookie(cookie)),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )


async def test_web_3_without_a_session_the_page_is_only_the_pairing_form(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        response = await pairing_page(server)
        assert response.status_code == 200
        [(action, method, fields)] = Forms(response.text).forms
        assert (action, str(method).lower()) == ("/session", "post")
        assert set(fields) == {"code", "form_token"}


async def test_web_3_a_code_pairs_once_and_gives_a_session(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        first = await pair(server, code)
        assert (first.status_code, first.headers["location"]) == (303, "/")
        again = await pair(server, code)
        assert again.status_code == 401
        assert COOKIE not in again.cookies
        home = await server.request("GET", "/", headers=with_cookie(session_of(first)))
        assert "laptop" in Forms(home.text).text or any(
            "laptop" in t for t in Forms(home.text).text
        )
        assert Forms(home.text).actions == ["/chat"]
        assert 'href="/signout"' in home.text


async def test_web_3_an_expired_code_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        server.clock.advance(TEN_MINUTES)
        assert (await pair(server, code)).status_code == 401


async def test_web_3_a_client_code_is_refused_and_not_used_up(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("scripts", DeviceKind.CLIENT)
        refused = await pair(server, code)
        assert (refused.status_code, COOKIE in refused.cookies) == (401, False)
        api = await server.request("POST", "/pair", json={"code": code}, headers=HOST)
        assert api.status_code == 200
        assert api.json()["kind"] == "client"


async def test_web_3_the_code_is_never_in_an_address_a_page_or_a_log(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        with capturing() as logs:
            wrong = "wrong-code-xyz-123"
            failed = await pair(server, wrong)
            good = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
            worked = await pair(server, good)
        for response, code in ((failed, wrong), (worked, good)):
            assert code not in response.text
            assert code not in str(response.url)
            assert code not in response.headers.get("location", "")
            assert all(code not in value for value in response.headers.values())
        written = " ".join(f"{r.getMessage()} {data(r)}" for r in logs.events())
        assert wrong not in written
        assert good not in written


async def test_web_3_failed_codes_count_and_a_refused_address_gets_a_plain_message(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        for _ in range(10):
            assert (await pair(server, "nope", address="10.0.0.9")).status_code == 401
        good = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        refused = await pair(server, good, address="10.0.0.9")
        assert refused.status_code == 429
        assert COOKIE not in refused.cookies
        assert "try again" in " ".join(Forms(refused.text).text).lower()
        # the same address is refused by the API too; another address is not
        assert (
            await server.request(
                "POST", "/pair", json={"code": good}, address="10.0.0.9", headers=HOST
            )
        ).status_code == 429
        assert (await pair(server, good, address="10.0.0.77")).status_code == 303


async def test_web_4_the_token_is_only_in_a_cookie_the_script_cannot_read(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        with capturing() as logs:
            response = await pair(server, code)
            cookie = session_of(response)
            home = await server.request("GET", "/", headers=with_cookie(cookie))
        header = response.headers["set-cookie"].lower()
        assert {"httponly", "samesite=strict", "path=/"} <= {a.strip() for a in header.split(";")}
        assert "secure" not in header
        for text in (response.text, home.text, response.headers["location"], str(response.url)):
            assert cookie not in text
        assert all(cookie not in v for k, v in response.headers.items() if k != "set-cookie")
        assert cookie not in " ".join(f"{r.getMessage()} {data(r)}" for r in logs.events())
        assert (await server.request("GET", "/tasks", cookie, headers=HOST)).status_code == 200


async def test_web_4_the_cookie_is_secure_over_https(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        headers = {"Host": "127.0.0.1:8765", "Origin": "https://127.0.0.1:8765"}
        response = await pair(server, code, headers=headers, scheme="https")
        assert "secure" in {a.strip() for a in response.headers["set-cookie"].lower().split(";")}


async def test_web_4_an_api_route_with_only_the_cookie_has_no_token(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        for url in ("/tasks", "/approvals", "/health"):
            response = await server.request("GET", url, headers=with_cookie(cookie))
            assert response.status_code == 401, url


async def test_web_4_a_client_token_in_the_cookie_is_not_a_session(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        token = server.pair_directly("scripts", DeviceKind.CLIENT)
        response = await server.request("GET", "/", headers=with_cookie(token))
        assert Forms(response.text).actions == ["/session"]


async def test_web_5_a_revoked_device_loses_its_session_at_once(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        assert server.devices.revoke("laptop")
        response = await server.request("GET", "/", headers=with_cookie(cookie))
        assert Forms(response.text).actions == ["/session"]
        cleared = response.headers["set-cookie"].lower()
        assert f"{COOKIE}=" in cleared
        assert "max-age=0" in cleared


async def test_web_5_sign_out_revokes_the_token_on_the_server(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        response = await sign_out(server, cookie)
        assert (response.status_code, response.headers["location"]) == (303, "/")
        assert "max-age=0" in response.headers["set-cookie"].lower()
        assert server.devices.lookup(cookie) is None
        assert (await server.request("GET", "/tasks", cookie, headers=HOST)).status_code == 401


async def test_web_6_a_sign_out_from_another_origin_or_without_the_form_token_changes_nothing(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        other = await sign_out(
            server, cookie, {**with_cookie(cookie), "Origin": "http://evil.example"}
        )
        assert other.status_code == 403
        bare = await server.request(
            "POST",
            "/signout",
            content=b"",
            headers={**with_cookie(cookie), "Content-Type": "application/x-www-form-urlencoded"},
        )
        assert bare.status_code == 403
        assert server.devices.lookup(cookie) is not None


async def test_web_5_the_home_page_has_no_form_that_signs_out(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        home = await server.request("GET", "/", headers=with_cookie(cookie))
        assert [(a, str(m).lower()) for a, m, _ in Forms(home.text).forms] == [("/chat", "post")]
        assert 'href="/signout"' in home.text


async def test_web_5_looking_at_the_sign_out_view_changes_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        first = await server.request("GET", "/signout", headers=with_cookie(cookie))
        again = await server.request("GET", "/signout", headers=with_cookie(cookie))
        assert (first.status_code, again.status_code) == (200, 200)
        assert server.devices.lookup(cookie) is not None
        [(action, method, _)] = Forms(first.text).forms
        assert (action, str(method).lower()) == ("/signout", "post")
        assert 'class="refuse"' in first.text
        assert "autofocus" in first.text.split("Cancel")[0].split("<a")[-1]


async def test_web_5_the_sign_out_view_without_a_session_goes_to_pairing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        response = await server.request("GET", "/signout", headers=HEADERS)
        assert (response.status_code, response.headers["location"]) == (303, "/")


async def test_web_6_a_sign_out_without_a_session_is_refused(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        response = await server.request(
            "POST", "/signout", content=b"form_token=x", headers=HEADERS
        )
        assert response.status_code == 403


async def test_web_6_a_pairing_from_another_origin_or_without_a_token_spends_no_code(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        forged = await pair(server, code, headers={**HEADERS, "Origin": "http://evil.example"})
        assert forged.status_code == 403
        no_token = await server.request(
            "POST", "/session", content=f"code={code}".encode(), headers=HEADERS
        )
        assert no_token.status_code == 403
        assert (await pair(server, code)).status_code == 303


async def test_web_23_pairing_and_sign_out_are_audited_on_the_web_channel(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        cookie = session_of(await pair(server, code))
        await sign_out(server, cookie)
        events = {e.kind: e for e in server.runtime.audit.without_task()}
        for kind in ("device_paired", "device_signed_out"):
            event = events[kind]
            assert (event.actor.name, event.outcome) == ("laptop", "ok")
            assert event.detail["channel"] == "web"
            assert code not in str(event)
            assert cookie not in str(event)


async def test_web_23_a_refused_pairing_is_logged_with_address_and_reason_only(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        with capturing() as logs:
            await pair(server, "secret-guess", address="10.0.0.9")
            await pair(server, "x", headers={**HEADERS, "Origin": "http://evil.example"})
        [failure] = logs.named("web_pairing_failed")
        assert data(failure) == {"address": "10.0.0.9"}
        [forged] = logs.named("web_refused")
        assert data(forged)["reason"] == "origin"
        assert "secret-guess" not in " ".join(str(data(r)) for r in logs.events())


def cookie_flags(response: httpx.Response) -> set[str]:
    return {
        part.strip().lower().split("=")[0] + "=" + part.partition("=")[2].strip().lower()
        for part in response.headers["set-cookie"].split(";")
    }


async def test_web_4_the_cookie_lasts_until_revoked_and_clearing_it_keeps_its_flags(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        paired = await pair(server, code)
        assert {"path=/", "samesite=strict", "httponly="} <= cookie_flags(paired)
        assert int(dict(f.split("=") for f in cookie_flags(paired))["max-age"]) > 30 * 24 * 3600
        assert paired.headers["cache-control"] == "no-store"
        cookie = session_of(paired)
        signed_out = await sign_out(server, cookie)
        assert {"path=/", "samesite=strict", "httponly="} <= cookie_flags(signed_out)
        assert signed_out.headers["cache-control"] == "no-store"
        server.devices.revoke("laptop")
        revoked = await server.request("GET", "/", headers=with_cookie(cookie))
        assert {"path=/", "samesite=strict", "httponly="} <= cookie_flags(revoked)


async def test_web_3_a_form_without_a_code_or_with_a_huge_body_pairs_nothing(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        token = form_token(await pairing_page(server), "/session")
        form = {**HEADERS, "Content-Type": "application/x-www-form-urlencoded"}
        empty = await server.request(
            "POST", "/session", content=f"form_token={token}".encode(), headers=form
        )
        assert empty.status_code == 401
        padded = f"code={code}&form_token={token}&pad={'x' * 2000}".encode()
        huge = await server.request("POST", "/session", content=padded, headers=form)
        assert huge.status_code == 403
        assert (await pair(server, code)).status_code == 303


async def test_web_3_a_name_already_paired_gets_a_plain_message_and_no_session(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        first = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        second = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        assert (await pair(server, first)).status_code == 303
        clash = await pair(server, second)
        assert clash.status_code == 409
        assert COOKIE not in clash.cookies
        assert "already paired" in " ".join(Forms(clash.text).text)


async def test_web_3_a_refused_address_is_told_when_to_come_back(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        for _ in range(10):
            await pair(server, "nope")
        refused = await pair(server, "nope")
        assert 0 < int(refused.headers["retry-after"]) <= 15 * 60


async def test_web_23_the_audit_names_a_browser_as_a_device_and_a_failed_sign_out_is_logged(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        with capturing() as logs:
            bare = await server.request("POST", "/signout", content=b"", headers=HEADERS)
        assert bare.status_code == 403
        [refused] = logs.named("web_refused")
        assert data(refused) == {"address": "10.0.0.5", "reason": "session"}
        assert refused.levelno == logging.WARNING
        await sign_out(server, cookie)
        kinds = {e.kind: e.actor.kind for e in server.runtime.audit.without_task()}
        assert kinds == {"device_paired": "device", "device_signed_out": "device"}


async def test_web_3_the_home_page_names_itself_and_links_to_the_two_things_to_do(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        home = (await server.request("GET", "/", headers=with_cookie(cookie))).text
        assert "<h1>" in home
        assert Forms(home).actions == ["/chat"]
        box = home.split('action="/chat"', 1)[1].split("</form>", 1)[0]
        assert '<textarea id="msg" name="text"' in box
        side = home.split('<aside class="side"', 1)[1].split("</aside>", 1)[0]
        assert '<a href="/approve">Approvals</a>' in side
        menu = side.split('<details class="menu">', 1)[1]
        assert '<a href="/signout">Sign out</a>' in menu


async def test_web_3_the_pairing_code_may_be_typed_in_lower_case(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        response = await pair(server, code.lower())
        assert response.status_code == 303
        assert server.devices.lookup(session_of(response)) is not None


async def test_web_3_the_pairing_box_does_not_fix_the_code_up_on_its_own(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        page = (await pairing_page(server)).text
        for attribute in ('autocapitalize="characters"', 'autocorrect="off"', 'spellcheck="false"'):
            assert attribute in page


async def test_web_3_a_refused_code_shows_its_notice_as_a_danger_notice(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        wrong = await pair(server, "NOTACODE")
        assert wrong.status_code == 401
        assert 'class="notice danger"' in wrong.text
        assert 'class="notice danger"' not in (await pairing_page(server)).text


async def test_web_3_the_start_pages_have_their_own_titles_and_mark_the_start_link(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        pairing = (await pairing_page(server)).text
        assert "<title>Pair this browser - AgentOS</title>" in pairing
        assert 'data-page="pairing"' in pairing
        cookie = await paired_browser(server)
        home = (await server.request("GET", "/", headers=with_cookie(cookie))).text
        assert "<title>Home - AgentOS</title>" in home
        assert 'data-page="home"' in home
        assert '<a href="/" aria-current="page"' in home


def browser_origin(page: httpx.Response) -> str:
    """The Origin a browser sends on a form post from `page` (Fetch: `null` under no-referrer)."""
    return "null" if page.headers["referrer-policy"] == "no-referrer" else ORIGIN


async def test_web_6_a_real_browser_form_post_from_our_page_is_let_through(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        for refused in ("null", "http://evil.example"):
            forged = await pair(server, code, headers={**HEADERS, "Origin": refused})
            assert forged.status_code == 403
        sent = browser_origin(await pairing_page(server))
        assert (await pair(server, code, headers={**HEADERS, "Origin": sent})).status_code == 303


PUBLIC = {"web": WebSettings("127.0.0.1", 8765, "https://access.sakha.dev")}
PUBLIC_HEADERS = {"Host": "access.sakha.dev", "Origin": "https://access.sakha.dev"}


def public_flags(response: httpx.Response) -> set[str]:
    return {a.strip().lower() for a in response.headers["set-cookie"].split(";")}


async def test_prx_3_the_cookie_is_secure_httponly_and_strict_behind_the_public_address(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=PUBLIC) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        page = await server.request("GET", "/", headers=PUBLIC_HEADERS)
        token = form_token(page, "/session")
        response = await server.request(
            "POST",
            "/session",
            content=f"code={code}&form_token={token}".encode(),
            headers={**PUBLIC_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
        )
        assert response.status_code == 303
        assert {"secure", "httponly", "samesite=strict"} <= public_flags(response)


async def test_prx_3_signing_out_clears_the_cookie_with_the_same_flags(tmp_path: Path) -> None:
    async with serving(tmp_path, options=PUBLIC) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        page = await server.request("GET", "/", headers=PUBLIC_HEADERS)
        form = f"code={code}&form_token={form_token(page, '/session')}".encode()
        form_type = {"Content-Type": "application/x-www-form-urlencoded"}
        paired = await server.request(
            "POST", "/session", content=form, headers={**PUBLIC_HEADERS, **form_type}
        )
        own = {**PUBLIC_HEADERS, "Cookie": f"{COOKIE}={session_of(paired)}"}
        confirm = await server.request("GET", "/signout", headers=own)
        out = await server.request(
            "POST",
            "/signout",
            content=f"form_token={form_token(confirm, '/signout')}".encode(),
            headers={**own, **form_type},
        )
        assert out.status_code == 303
        assert {"secure", "httponly", "samesite=strict"} <= public_flags(out)


async def test_prx_5_without_a_public_address_the_cookie_is_not_secure_over_http(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        code = server.devices.create_pairing_code("laptop", DeviceKind.DEVICE)
        assert "secure" not in public_flags(await pair(server, code))


async def test_prx_5_without_a_public_address_clearing_the_cookie_is_not_secure(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        signed_out = await sign_out(server, cookie)
        assert "secure" not in public_flags(signed_out)
        assert "path=/" in public_flags(signed_out)
        server.devices.revoke("laptop")
        ended = await server.request("GET", "/", headers=with_cookie(cookie))
        assert "secure" not in public_flags(ended)
        assert "path=/" in public_flags(ended)


async def test_prx_3_the_ended_session_page_clears_the_cookie_as_secure_behind_the_public_address(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=PUBLIC) as server:
        ended = await server.request(
            "GET", "/", headers={**PUBLIC_HEADERS, "Cookie": f"{COOKIE}=gone"}
        )
        assert {"secure", "path=/"} <= public_flags(ended)
