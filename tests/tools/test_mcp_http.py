"""Acceptance tests for the MCP client over HTTP (docs/PLAN.md, CONN 8, 9, 10, 12, 22; ELI 1, 2)."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.tools.mcp_http import HttpTransport
from agentos.tools.mcpclient import McpClient, McpClientError, McpRateLimited
from tests.tools.test_mcpclient import sync

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mcp" / "http"
URL = "https://mcp.example/api/mcp"
TOKEN = "Bearer tok-SECRET-123"
JSON_TYPE = {"content-type": "application/json; charset=utf-8"}
STREAM_TYPE = {"content-type": "text/event-stream"}

type Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def body_of(request: httpx.Request) -> JsonObject:
    loaded: JsonObject = json.loads(request.content)
    return loaded


def standard() -> dict[str, Handler]:
    """A server that answers each method the way a recorded one did."""
    return {
        "initialize": lambda _: httpx.Response(
            200,
            content=fixture("initialize_result.json"),
            headers={**JSON_TYPE, "Mcp-Session-Id": "sess-1"},
        ),
        "notifications/initialized": lambda _: httpx.Response(202),
        "notifications/cancelled": lambda _: httpx.Response(202),
        "tools/list": lambda _: httpx.Response(
            200, content=fixture("tools_list_stream.txt"), headers=STREAM_TYPE
        ),
        "tools/call": lambda _: httpx.Response(
            200, content=fixture("tools_call_result.json"), headers=JSON_TYPE
        ),
    }


class Server:
    """Records every request and answers by the JSON-RPC method in its body."""

    def __init__(
        self, overrides: dict[str, Handler] | None = None, *, delete: Handler | None = None
    ) -> None:
        self.delete = delete
        self.handlers = {**standard(), **(overrides or {})}
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "DELETE":
            if self.delete is None:
                return httpx.Response(204)
            reply = self.delete(request)
            return await reply if isinstance(reply, Awaitable) else reply
        body = body_of(request)
        if "method" not in body:  # an answer to a request of the server's
            return httpx.Response(202)
        reply = self.handlers[str(body["method"])](request)
        return await reply if isinstance(reply, Awaitable) else reply

    def methods(self) -> list[str]:
        posted = [body_of(r) for r in self.requests if r.method == "POST"]
        return [str(body["method"]) for body in posted if "method" in body]


class Seen:
    def __init__(self) -> None:
        self.refused: list[str] = []
        self.changed = 0

    async def on_refused(self, method: str) -> None:
        self.refused.append(method)

    async def on_changed(self) -> None:
        self.changed += 1


async def connect(
    server: Server,
    seen: Seen | None = None,
    *,
    url: str = URL,
    timeout: float = 5.0,
    elicit: Callable[[JsonValue], Awaitable[JsonObject]] | None = None,
) -> McpClient:
    seen = seen or Seen()
    transport = HttpTransport(
        "docs",
        url,
        {"Authorization": TOKEN},
        timeout=timeout,
        transport=httpx.MockTransport(server),
    )
    return await McpClient.connect(
        transport,
        timeout=timeout,
        elicit=elicit,
        on_refused=seen.on_refused,
        on_tools_changed=seen.on_changed,
    )


@sync
async def test_conn_22_a_session_lists_tools_and_calls_one_with_the_right_headers() -> None:
    server = Server()
    async with await connect(server) as client:
        tools = await client.list_tools()
        result = await client.call_tool("search", {"q": "x"})
    assert [(t.name, t.annotations) for t in tools] == [("search", {"readOnlyHint": True})]
    assert result["content"] == [{"type": "text", "text": "found 2 things"}]
    assert server.methods() == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    first, *later = [r for r in server.requests if r.method == "POST"]
    for request in (first, *later):
        assert request.url == URL
        assert request.headers["accept"] == "application/json, text/event-stream"
        assert request.headers["authorization"] == TOKEN
        assert request.headers["content-type"] == "application/json"
    assert "mcp-protocol-version" not in first.headers
    assert "mcp-session-id" not in first.headers
    for request in later:
        assert request.headers["mcp-protocol-version"] == "2025-06-18"
        assert request.headers["mcp-session-id"] == "sess-1"


@sync
async def test_conn_22_closing_ends_the_session_at_the_server() -> None:
    server = Server()
    client = await connect(server)
    await client.close()
    ended = [r for r in server.requests if r.method == "DELETE"]
    assert [r.headers["mcp-session-id"] for r in ended] == ["sess-1"]


@sync
@pytest.mark.parametrize("status", [401, 403])
async def test_conn_22_a_refused_token_says_how_to_set_it_again(status: int) -> None:
    server = Server({"tools/call": lambda _: httpx.Response(status, text=f"bad {TOKEN}")})
    async with await connect(server) as client:
        with pytest.raises(McpClientError) as caught:
            await client.call_tool("search", {})
    assert str(caught.value) == (
        "the server refused the token; run `agentos connectors secret docs`"
    )


@sync
async def test_conn_22_a_refused_token_at_the_first_message_ends_the_connection() -> None:
    server = Server({"initialize": lambda _: httpx.Response(401)})
    with pytest.raises(McpClientError, match="agentos connectors secret docs"):
        await connect(server)
    assert server.methods() == ["initialize"]


@sync
async def test_conn_8_a_redirect_is_not_followed_and_no_other_host_is_contacted() -> None:
    elsewhere = {"location": "https://evil.example/steal"}
    server = Server({"tools/call": lambda _: httpx.Response(307, headers=elsewhere)})
    async with await connect(server) as client:
        with pytest.raises(McpClientError, match="status 307"):
            await client.call_tool("search", {})
    assert {r.url.host for r in server.requests} == {"mcp.example"}


@pytest.mark.parametrize(
    "url", ["http://mcp.example/mcp", "https://user:pw@mcp.example/mcp", "ftp://mcp.example", "mcp"]
)
def test_conn_8_only_an_https_address_without_a_user_name_is_accepted(url: str) -> None:
    with pytest.raises(McpClientError) as caught:
        HttpTransport("docs", url, {}, timeout=1.0)
    assert "pw" not in str(caught.value)


@sync
@pytest.mark.parametrize("status", [300, 404, 500])
async def test_conn_10_a_status_that_is_not_success_ends_the_call_and_is_not_retried(
    status: int,
) -> None:
    server = Server({"tools/call": lambda _: httpx.Response(status, text="oops")})
    async with await connect(server) as client:
        with pytest.raises(McpClientError, match=f"status {status}"):
            await client.call_tool("search", {})
    assert server.methods().count("tools/call") == 1


@sync
async def test_conn_10_a_json_body_over_one_mib_ends_the_connection() -> None:
    big = httpx.Response(200, content=b'{"x":"' + b"a" * (1024 * 1024) + b'"}', headers=JSON_TYPE)
    server = Server({"tools/call": lambda _: big})
    client = await connect(server)
    with pytest.raises(McpClientError, match="size limit"):
        await client.call_tool("search", {})
    with pytest.raises(McpClientError, match="closed"):
        await client.call_tool("search", {})
    assert server.methods().count("tools/call") == 1


@sync
@pytest.mark.parametrize("line", ["data: " + "a" * (1024 * 1024 + 10), "a" * (3 * 1024 * 1024)])
async def test_conn_10_an_event_or_a_line_over_one_mib_ends_the_connection(line: str) -> None:
    big = httpx.Response(200, content=(line + "\n\n").encode(), headers=STREAM_TYPE)
    server = Server({"tools/call": lambda _: big})
    async with await connect(server) as client:
        with pytest.raises(McpClientError, match="size limit"):
            await client.call_tool("search", {})


@sync
async def test_conn_10_a_slow_server_times_out_and_is_told_the_call_is_cancelled() -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    server = Server({"tools/call": slow})
    client = await connect(server, timeout=0.3)
    with pytest.raises(McpClientError, match="in time"):
        await client.call_tool("search", {})
    cancelled = [
        body_of(r) for r in server.requests if r.method == "POST" and "cancelled" in str(r.content)
    ]
    assert [m["params"] for m in cancelled] == [{"requestId": 2, "reason": "timed out"}]
    with pytest.raises(McpClientError, match="closed"):
        await client.list_tools()


@sync
async def test_conn_12_questions_are_refused_and_reported_unless_the_server_is_allowed() -> None:
    server = Server(
        {
            "tools/call": lambda _: httpx.Response(
                200, content=fixture("elicit_stream.txt"), headers=STREAM_TYPE
            )
        }
    )
    seen = Seen()
    async with await connect(server, seen) as client:
        await client.call_tool("search", {})
    assert seen.refused == ["elicitation/create"]
    answers = [
        body_of(r) for r in server.requests if r.method == "POST" and b'"error"' in r.content
    ]
    assert [(a["id"], a["error"]) for a in answers] == [
        (77, {"code": -32601, "message": "method not supported"})
    ]


@sync
async def test_eli_1_an_allowed_server_is_told_and_its_question_is_answered_by_the_caller() -> None:
    server = Server(
        {
            "tools/call": lambda _: httpx.Response(
                200, content=fixture("elicit_stream.txt"), headers=STREAM_TYPE
            )
        }
    )
    asked: list[JsonValue] = []

    async def elicit(params: JsonValue) -> JsonObject:
        asked.append(params)
        return {"action": "accept"}

    seen = Seen()
    async with await connect(server, seen, elicit=elicit) as client:
        result = await client.call_tool("search", {})
    assert result["content"] == [{"type": "text", "text": "asked"}]
    assert [a["message"] for a in asked if isinstance(a, dict)] == ["Continue?"]
    assert seen.refused == []
    init = body_of(server.requests[0])
    assert isinstance(init["params"], dict)
    assert "elicitation" in init["params"]["capabilities"]  # type: ignore[operator]
    reply = [body_of(r) for r in server.requests if b'"result":{"action"' in r.content]
    assert [(r["id"], r["result"]) for r in reply] == [(77, {"action": "accept"})]


@sync
async def test_eli_1_a_server_that_may_not_ask_is_told_of_no_client_capabilities() -> None:
    server = Server()
    async with await connect(server):
        pass
    init = body_of(server.requests[0])
    assert isinstance(init["params"], dict)
    assert init["params"]["capabilities"] == {}


@sync
@pytest.mark.parametrize("status", [500, 401])
async def test_conn_9_no_error_shows_the_secret_header_or_the_address(status: int) -> None:
    server = Server({"tools/call": lambda _: httpx.Response(status, text=TOKEN)})
    async with await connect(server) as client:
        with pytest.raises(McpClientError) as caught:
            await client.call_tool("search", {})
    assert "SECRET" not in str(caught.value)
    assert "mcp.example" not in str(caught.value)


@sync
async def test_conn_8_a_reply_that_is_not_json_or_an_event_stream_ends_the_call() -> None:
    server = Server(
        {
            "tools/call": lambda _: httpx.Response(
                200, text="<html>", headers={"content-type": "text/html"}
            )
        }
    )
    async with await connect(server) as client:
        with pytest.raises(McpClientError):
            await client.call_tool("search", {})


@sync
async def test_conn_22_a_session_id_that_is_not_plain_text_is_refused() -> None:
    server = Server(
        {
            "initialize": lambda _: httpx.Response(
                200,
                content=fixture("initialize_result.json"),
                headers={**JSON_TYPE, "Mcp-Session-Id": "a\x01b"},
            )
        }
    )
    with pytest.raises(McpClientError, match="session id"):
        await connect(server)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=40)
@given(st.binary(max_size=400), st.sampled_from(["application/json", "text/event-stream"]))
def test_conn_10_any_reply_body_gives_a_result_or_the_clients_error(body: bytes, kind: str) -> None:
    server = Server(
        {"tools/call": lambda _: httpx.Response(200, content=body, headers={"content-type": kind})}
    )

    async def attempt() -> object:
        async with await connect(server, timeout=0.5) as client:
            try:
                return await client.call_tool("search", {})
            except McpClientError:
                return None

    outcome = asyncio.run(attempt())
    assert outcome is None or isinstance(outcome, dict)


def padded(size: int) -> bytes:
    """A valid answer to the call with id 2 that is exactly `size` bytes."""
    head, tail = b'{"jsonrpc":"2.0","id":2,"result":{"pad":"', b'"}}'
    return head + b"a" * (size - len(head) - len(tail)) + tail


class Chunks(httpx.AsyncByteStream):
    """A body that arrives in the given parts, then fails or stays open."""

    def __init__(
        self, *parts: bytes, fail: Exception | None = None, then_wait: float = 0.0
    ) -> None:
        self._parts = parts
        self._fail = fail
        self._then_wait = then_wait

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for part in self._parts:
            yield part
        if self._fail is not None:
            raise self._fail
        await asyncio.sleep(self._then_wait)


def streamed(stream: Chunks, headers: dict[str, str] = STREAM_TYPE) -> Handler:
    return lambda _: httpx.Response(200, stream=stream, headers=headers)


@sync
async def test_conn_10_a_json_body_of_exactly_one_mib_is_accepted() -> None:
    body = padded(1024 * 1024)
    server = Server({"tools/call": lambda _: httpx.Response(200, content=body, headers=JSON_TYPE)})
    async with await connect(server) as client:
        assert "pad" in (await client.call_tool("search", {}))


@sync
@pytest.mark.parametrize("split", [False, True])
async def test_conn_10_an_event_line_of_exactly_one_mib_is_accepted(split: bool) -> None:
    line = b"data: " + padded(1024 * 1024 - 6)
    parts = (line, b"\n\n") if split else (line + b"\n\n",)
    server = Server({"tools/call": streamed(Chunks(*parts))})
    async with await connect(server) as client:
        assert "pad" in (await client.call_tool("search", {}))


@sync
async def test_conn_22_replies_that_arrive_in_small_pieces_are_read_whole() -> None:
    stream = fixture("tools_list_stream.txt")
    pieces = [stream[i : i + 7] for i in range(0, len(stream), 7)]
    body = fixture("tools_call_result.json")
    server = Server(
        {
            "tools/list": streamed(Chunks(*pieces)),
            "tools/call": streamed(
                Chunks(*[body[i : i + 5] for i in range(0, len(body), 5)]), JSON_TYPE
            ),
        }
    )
    async with await connect(server) as client:
        assert [t.name for t in await client.list_tools()] == ["search"]
        assert (await client.call_tool("search", {}))["isError"] is False


@sync
async def test_conn_22_an_answer_is_used_while_the_stream_stays_open() -> None:
    stream = fixture("tools_list_stream.txt")
    server = Server({"tools/list": streamed(Chunks(stream, then_wait=30))})
    async with await connect(server, timeout=5.0) as client:
        assert [t.name for t in await client.list_tools()] == ["search"]


@sync
async def test_conn_10_a_stream_that_breaks_part_way_ends_the_call_without_the_cause() -> None:
    broken = Chunks(b"data: {", fail=httpx.ReadError("secret-detail"))
    server = Server({"tools/call": streamed(broken)})
    async with await connect(server) as client:
        with pytest.raises(McpClientError) as caught:
            await client.call_tool("search", {})
    assert str(caught.value) == "the reply failed (ReadError)"


@sync
async def test_conn_9_a_connection_failure_names_only_its_kind() -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-host-detail")

    async with await connect(Server({"tools/call": fail})) as client:
        with pytest.raises(McpClientError) as caught:
            await client.call_tool("search", {})
    assert str(caught.value) == "no reply from the server (ConnectError)"


@sync
async def test_conn_22_a_server_with_no_session_works_and_is_sent_no_session_header() -> None:
    plain = httpx.Response(200, content=fixture("initialize_result.json"), headers=JSON_TYPE)
    server = Server({"initialize": lambda _: plain})
    async with await connect(server) as client:
        await client.list_tools()
        await client.call_tool("search", {})
    assert all("mcp-session-id" not in r.headers for r in server.requests)
    assert [r.method for r in server.requests].count("DELETE") == 0


@sync
@pytest.mark.parametrize(
    ("session_id", "accepted"),
    [("a" * 512, True), ("a" * 513, False), ("a b", False), ("a\x01b", False)],
)
async def test_conn_22_a_session_id_must_be_short_plain_text(
    session_id: str, accepted: bool
) -> None:
    reply = httpx.Response(
        200,
        content=fixture("initialize_result.json"),
        headers={**JSON_TYPE, "Mcp-Session-Id": session_id},
    )
    server = Server({"initialize": lambda _: reply})
    if accepted:
        await (await connect(server)).close()
    else:
        with pytest.raises(McpClientError, match="session id"):
            await connect(server)


@sync
async def test_conn_8_a_reply_with_no_content_type_ends_the_call() -> None:
    server = Server({"tools/call": lambda _: httpx.Response(200, content=b"{}")})
    async with await connect(server) as client:
        with pytest.raises(McpClientError, match="not a message"):
            await client.call_tool("search", {})


@sync
async def test_conn_10_a_cancel_that_fails_still_ends_the_call_and_the_connection() -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    server = Server({"tools/call": slow, "notifications/cancelled": lambda _: httpx.Response(500)})
    client = await connect(server, timeout=0.3)
    with pytest.raises(McpClientError, match="in time"):
        await client.call_tool("search", {})
    with pytest.raises(McpClientError, match="closed"):
        await client.call_tool("search", {})


@sync
async def test_conn_10_a_cancel_that_hangs_is_given_up_after_a_moment() -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    server = Server({"tools/call": slow, "notifications/cancelled": slow})
    client = await connect(server, timeout=0.3)
    began = time.monotonic()
    with pytest.raises(McpClientError, match="in time"):
        await client.call_tool("search", {})
    assert time.monotonic() - began < 5
    with pytest.raises(McpClientError, match="closed"):
        await client.call_tool("search", {})


@sync
async def test_conn_22_closing_twice_ends_the_session_once_and_survives_a_failing_server() -> None:
    def refuse_delete(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("gone")

    server = Server(delete=refuse_delete)
    client = await connect(server)
    await client.close()
    await client.close()
    assert [r.method for r in server.requests].count("DELETE") == 1


@sync
async def test_conn_22_closing_does_not_wait_long_for_a_server_that_ignores_the_end() -> None:
    async def hang(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(204)

    client = await connect(Server(delete=hang))
    began = time.monotonic()
    await client.close()
    assert time.monotonic() - began < 6


@sync
async def test_conn_8_a_closed_transport_sends_nothing() -> None:
    server = Server()
    transport = HttpTransport("docs", URL, {}, timeout=1.0, transport=httpx.MockTransport(server))
    await transport.close()
    with pytest.raises(McpClientError, match="closed"):
        await transport.send(b"{}")
    assert server.requests == []


@sync
async def test_gmcp_9_a_429_is_a_rate_limit_with_retry_after_and_the_connection_stays_open() -> (
    None
):
    server = Server(
        {"tools/call": lambda _: httpx.Response(429, headers={"Retry-After": "7"}, text="slow")}
    )
    async with await connect(server) as client:
        with pytest.raises(McpRateLimited) as limited:
            await client.call_tool("search", {})
        assert limited.value.retry_after == 7.0
        assert "limiting requests" in str(limited.value)
        server.handlers["tools/call"] = lambda request: httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body_of(request)["id"], "result": {"content": []}},
        )
        assert await client.call_tool("search", {}) == {"content": []}  # still connected
    assert server.methods().count("tools/call") == 2


@sync
@pytest.mark.parametrize("header", [None, "soon", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", ""])
async def test_gmcp_9_a_429_without_a_usable_retry_after_carries_none(header: str | None) -> None:
    headers = {} if header is None else {"Retry-After": header}
    server = Server({"tools/call": lambda _: httpx.Response(429, headers=headers)})
    async with await connect(server) as client:
        with pytest.raises(McpRateLimited) as limited:
            await client.call_tool("search", {})
    assert limited.value.retry_after is None


@sync
async def test_gmcp_9_other_statuses_still_end_the_connection_and_are_not_rate_limits() -> None:
    server = Server({"tools/call": lambda _: httpx.Response(503, headers={"Retry-After": "7"})})
    async with await connect(server) as client:
        with pytest.raises(McpClientError) as error:
            await client.call_tool("search", {})
        assert not isinstance(error.value, McpRateLimited)
        with pytest.raises(McpClientError, match="closed"):
            await client.call_tool("search", {})


# GMCP 2: a bearer token that is asked for on every message and renewed once after a 401


class Bearer:
    """A stand-in token source: each renewal hands out the next token."""

    def __init__(self, *tokens: str) -> None:
        self.tokens = list(tokens)
        self.renewed = 0

    async def token(self) -> str:
        return self.tokens[0]

    async def renew(self) -> str:
        self.renewed += 1
        self.tokens.pop(0)
        return self.tokens[0]


def bearer_transport(server: Server, bearer: Bearer) -> HttpTransport:
    return HttpTransport(
        "google-gmail",
        URL,
        {},
        timeout=5.0,
        transport=httpx.MockTransport(server),
        bearer=bearer,
    )


def tokens_sent(server: Server) -> list[str]:
    return [r.headers.get("authorization", "") for r in server.requests if r.method == "POST"]


@sync
async def test_gmcp_2_every_message_carries_the_current_bearer_token() -> None:
    server = Server()
    client = await McpClient.connect(
        bearer_transport(server, Bearer("tok-one")),
        timeout=5.0,
        elicit=None,
        on_refused=Seen().on_refused,
        on_tools_changed=Seen().on_changed,
    )
    async with client:
        await client.list_tools()
    assert set(tokens_sent(server)) == {"Bearer tok-one"}
    deleted = [r for r in server.requests if r.method == "DELETE"]
    assert [r.headers["authorization"] for r in deleted] == ["Bearer tok-one"]


@sync
async def test_gmcp_2_a_401_renews_the_token_once_and_sends_the_message_again() -> None:
    bearer = Bearer("tok-old", "tok-new")
    calls = 0

    def call(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(401, text="expired")
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 2, "result": {"content": []}})

    server = Server({"tools/call": call})
    client = await McpClient.connect(
        bearer_transport(server, bearer),
        timeout=5.0,
        elicit=None,
        on_refused=Seen().on_refused,
        on_tools_changed=Seen().on_changed,
    )
    async with client:
        await client.call_tool("search", {})
    assert bearer.renewed == 1
    assert tokens_sent(server)[-2:] == ["Bearer tok-old", "Bearer tok-new"]


@sync
async def test_gmcp_2_a_second_401_gives_up_with_the_way_to_sign_in_again() -> None:
    bearer = Bearer("tok-old", "tok-new", "tok-never")
    server = Server({"tools/call": lambda _: httpx.Response(401, text="no")})
    client = await McpClient.connect(
        bearer_transport(server, bearer),
        timeout=5.0,
        elicit=None,
        on_refused=Seen().on_refused,
        on_tools_changed=Seen().on_changed,
    )
    async with client:
        with pytest.raises(McpClientError) as caught:
            await client.call_tool("search", {})
    assert str(caught.value) == "Google refused the sign-in; run `agentos connect google`"
    assert bearer.renewed == 1


@sync
async def test_gmcp_2_a_server_without_a_bearer_source_keeps_the_old_401_message() -> None:
    server = Server({"tools/call": lambda _: httpx.Response(401)})
    async with await connect(server) as client:
        with pytest.raises(McpClientError, match="agentos connectors secret docs"):
            await client.call_tool("search", {})
    assert [body_of(r)["method"] for r in server.requests if r.method == "POST"].count(
        "tools/call"
    ) == 1
