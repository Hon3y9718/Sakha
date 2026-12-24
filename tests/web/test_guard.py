"""Acceptance tests for the host check, the forged-request check and the logs (WEB 2, 6, 7, 23)."""

import asyncio
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from agentos.web.guard import FormTokens, Guard, WebSettings, check_post, read_form
from tests.server.harness import serving
from tests.support.logs import capturing, data

pytestmark = pytest.mark.anyio

LISTEN = ["127.0.0.1", "::1", "10.0.0.5", "192.168.1.7", "fd00::5"]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def allowed(listen: str, port: int) -> set[str]:
    names = {listen, "localhost", "127.0.0.1"} if listen in ("127.0.0.1", "::1") else {listen}
    return {authority(name, port) for name in names}


async def fetch(app: Starlette, host: str | None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, client=("10.0.0.9", 4000))
    async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
        request = client.build_request("GET", "/")
        del request.headers["host"]
        if host is not None:
            request.headers["host"] = host
        return await client.send(request)


def page_app(settings: WebSettings, hit: list[str]) -> Starlette:
    def page(_: Request) -> Response:
        hit.append("page")
        return PlainTextResponse("page")

    app = Starlette(routes=[Route("/", page)])
    app.add_middleware(Guard, settings=settings)
    return app


@st.composite
def sent_hosts(draw: st.DrawFn, listen: str, port: int) -> str:
    own = sorted(allowed(listen, port))
    name = st.one_of(
        st.sampled_from(["127.0.0.1", "localhost", "::1", "10.0.0.5", "evil.example", "LOCALHOST"]),
        st.from_regex(r"[a-z0-9.\-]{1,20}", fullmatch=True),
        st.ip_addresses().map(str),
    )
    other_port = st.integers(0, 65535)
    return draw(
        st.one_of(
            st.sampled_from(own),
            st.tuples(name, other_port).map(lambda pair: authority(*pair)),
            st.text(st.characters(min_codepoint=33, max_codepoint=126), max_size=12),
        )
    )


@settings(max_examples=300, deadline=None)
@given(data=st.data(), listen=st.sampled_from(LISTEN), port=st.integers(1, 65535))
def test_web_2_only_the_listen_address_with_its_port_gets_a_page(
    data: st.DataObject, listen: str, port: int
) -> None:
    sent = data.draw(sent_hosts(listen, port))
    hit: list[str] = []
    response = asyncio.run(fetch(page_app(WebSettings(listen, port), hit), sent))
    if sent.lower() in allowed(listen, port):
        assert (response.status_code, hit) == (200, ["page"])
    else:
        assert (response.status_code, response.content, hit) == (421, b"", [])


def test_web_2_a_request_without_a_host_is_refused() -> None:
    hit: list[str] = []
    response = asyncio.run(fetch(page_app(WebSettings("127.0.0.1", 8765), hit), None))
    assert (response.status_code, hit) == (421, [])


async def test_web_2_a_wrong_host_reaches_no_page_and_no_api_route(tmp_path: Path) -> None:
    async with serving(tmp_path, options={"web": WebSettings("10.0.0.5", 8765)}) as server:
        token = server.pair_directly("laptop")
        for url in ("/", "/tasks", "/static/agentos.js", "/events", "/nothing"):
            for host in ("evil.example", "10.0.0.5", "10.0.0.5:9", "[::1]:8765"):
                response = await server.request("GET", url, token, headers={"Host": host})
                assert (response.status_code, response.content) == (421, b""), (url, host)
        own = await server.request("GET", "/tasks", token, headers={"Host": "10.0.0.5:8765"})
        assert own.status_code == 200


def test_web_23_a_refused_host_is_logged_with_the_address_and_a_reason_only() -> None:
    with capturing("agentos.events") as logs:
        asyncio.run(fetch(page_app(WebSettings("127.0.0.1", 8765), []), "evil.example:8765"))
    [record] = logs.named("web_refused")
    assert data(record) == {"address": "10.0.0.9", "reason": "host"}


async def test_web_7_a_streamed_response_is_passed_on_as_it_is_made() -> None:
    first_sent, release = asyncio.Event(), asyncio.Event()
    seen: list[Message] = []

    async def stream(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"one", "more_body": True})
        first_sent.set()
        await release.wait()
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def receive() -> Message:
        await asyncio.Event().wait()
        raise AssertionError("never read")

    async def out(message: Message) -> None:
        seen.append(message)

    scope: Scope = {
        "type": "http",
        "headers": [(b"host", b"127.0.0.1:8765")],
        "client": ("10.0.0.9", 4000),
    }
    run = asyncio.create_task(Guard(stream, WebSettings("127.0.0.1", 8765))(scope, receive, out))
    await first_sent.wait()
    assert [message["type"] for message in seen] == ["http.response.start", "http.response.body"]
    assert (b"x-frame-options", b"DENY") in seen[0]["headers"]
    release.set()
    await run


def request_from(
    origin: str | None,
    body: bytes = b"",
    host: bytes | None = b"10.0.0.5:8765",
    client: bool = True,
) -> Request:
    headers = [] if host is None else [(b"host", host)]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": "/x",
        "query_string": b"",
        "headers": headers,
        "server": ("10.0.0.5", 8765),
        "client": ("10.0.0.9", 4000) if client else None,
    }

    async def receive() -> Message:
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


OWN = "http://10.0.0.5:8765"
TOKEN = FormTokens().issue("cookie-value")


def test_web_6_a_post_with_its_own_origin_and_the_right_token_is_allowed() -> None:
    assert check_post(request_from(OWN), {"form_token": TOKEN}, TOKEN) is None


@settings(max_examples=300)
@given(
    origin=st.one_of(
        st.none(),
        st.sampled_from(
            [
                OWN,
                "null",
                "",
                "http://",
                "http://evil.example",
                "http://10.0.0.5",
                "http://10.0.0.5:9999",
                "https://10.0.0.5:8765",
                "http://10.0.0.5:8765/",
                "http://10.0.0.5:8765.evil.example",
                "http://127.0.0.1:8765",
            ]
        ),
        st.text(),
    ),
    token=st.one_of(st.none(), st.sampled_from(["", "wrong", TOKEN[:-1], TOKEN + "0"]), st.text()),
)
def test_web_6_any_other_origin_or_token_is_refused_and_logged(
    origin: str | None, token: str | None
) -> None:
    form = {} if token is None else {"form_token": token}
    with capturing("agentos.events") as logs:
        response = check_post(request_from(origin), form, TOKEN)
    assert response is not None
    assert (response.status_code, response.body) == (403, b"")
    [record] = logs.named("web_refused")
    fields = data(record)
    assert fields["address"] == "10.0.0.9"
    assert fields["reason"] in ("origin", "form_token")
    assert TOKEN not in str(fields)


def test_web_6_a_request_without_a_host_is_refused_whatever_its_origin() -> None:
    with capturing("agentos.events") as logs:
        response = check_post(request_from("http://", host=None), {"form_token": TOKEN}, TOKEN)
    assert response is not None
    assert response.status_code == 403
    assert data(logs.named("web_refused")[0])["address"] == "10.0.0.9"


def test_web_6_a_refusal_without_a_client_address_says_so() -> None:
    with capturing("agentos.events") as logs:
        check_post(request_from(None, client=False), {}, TOKEN)
    assert data(logs.named("web_refused")[0])["address"] == "unknown"


def test_web_6_the_reason_is_the_origin_when_it_is_wrong_and_the_token_when_only_that_is() -> None:
    with capturing("agentos.events") as logs:
        check_post(request_from("http://evil.example"), {"form_token": TOKEN}, TOKEN)
        check_post(request_from(OWN), {"form_token": "wrong"}, TOKEN)
    assert [data(r)["reason"] for r in logs.named("web_refused")] == ["origin", "form_token"]


def test_web_6_a_token_belongs_to_one_session_and_one_start_of_the_server() -> None:
    tokens = FormTokens()
    assert tokens.issue("cookie-a") == tokens.issue("cookie-a")
    assert tokens.issue("cookie-a") != tokens.issue("cookie-b")
    assert FormTokens().issue("cookie-a") != tokens.issue("cookie-a")
    assert len(TOKEN) == 64


async def test_web_6_the_form_is_read_from_the_body_and_a_huge_one_counts_as_empty() -> None:
    form = await read_form(request_from(OWN, b"form_token=abc%20d&x=1&x=2"))
    assert form == {"form_token": "abc d", "x": "2"}
    assert await read_form(request_from(OWN, b"a=" + b"b" * 200_000)) == {}
