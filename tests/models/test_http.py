"""Acceptance tests for the real HTTP transport, run offline (docs/PLAN.md, MOD 6)."""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from agentos.models.http import HttpResponse, HttpxTransport, TransportError


def post(handler: httpx.MockTransport) -> HttpResponse:
    transport = HttpxTransport(timeout=7.5, transport=handler)  # not httpx's own default
    return asyncio.run(
        transport.post_json("https://api.example.com/v1/chat", {"X-Test": "yes"}, {"a": 1})
    )


# MOD 6


@pytest.mark.parametrize(("status", "text"), [(200, "fine"), (429, "slow down"), (500, "oops")])
def test_mod_6_the_json_and_headers_go_out_and_whatever_status_comes_back_is_returned(
    status: int, text: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, text=text)

    assert post(httpx.MockTransport(handler)) == HttpResponse(status, text)
    (request,) = seen
    assert (request.method, str(request.url)) == ("POST", "https://api.example.com/v1/chat")
    assert request.headers["X-Test"] == "yes"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content) == {"a": 1}


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
def test_mod_6_no_reply_at_all_is_a_transport_error_that_does_not_echo_the_failure(
    failure: httpx.HTTPError,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure

    with pytest.raises(TransportError) as caught:
        post(httpx.MockTransport(handler))
    assert str(failure) not in str(caught.value)
    assert type(failure).__name__ in str(caught.value)


def test_mod_6_a_redirect_is_returned_as_it_is_and_never_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://elsewhere.example.com/"})

    assert post(httpx.MockTransport(handler)).status == 302


def test_mod_6_the_timeout_applies_to_every_request() -> None:
    seen: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, text="ok")

    post(httpx.MockTransport(handler))
    assert seen == [{"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}]


# STM 1: a reply that arrives in pieces


class Pieces(httpx.AsyncByteStream):
    """A response body that hands over its pieces one at a time and notes how it ended."""

    def __init__(self, pieces: list[bytes], hold_after: int | None = None) -> None:
        self._pieces = pieces
        self._hold_after = hold_after
        self.release = asyncio.Event()
        self.closed = False
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for number, piece in enumerate(self._pieces):
            if number == self._hold_after:
                await self.release.wait()
            self.sent += 1
            yield piece

    async def aclose(self) -> None:
        self.closed = True


def read_lines(handler: httpx.MockTransport, timeout: float = 7.5) -> tuple[int, list[str]]:
    async def go() -> tuple[int, list[str]]:
        transport = HttpxTransport(timeout=timeout, transport=handler)
        async with transport.stream_json(
            "https://api.example.com/s", {"X-Test": "yes"}, {"a": 1}
        ) as stream:
            return stream.status, [line async for line in stream.lines]

    return asyncio.run(go())


def test_stm_1_the_request_goes_out_and_the_lines_come_back_without_their_line_endings() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"data: one\r\n\r\ndata: two\n\nlast")

    status, lines = read_lines(httpx.MockTransport(handler))
    assert (status, lines) == (200, ["data: one", "", "data: two", "", "last"])
    (request,) = seen
    assert (request.method, str(request.url)) == ("POST", "https://api.example.com/s")
    assert request.headers["X-Test"] == "yes"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content) == {"a": 1}


@pytest.mark.parametrize("status", [401, 429, 500])
def test_stm_1_an_error_status_is_returned_with_its_body_as_lines(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="no\nthanks")

    assert read_lines(httpx.MockTransport(handler)) == (status, ["no", "thanks"])


def test_stm_1_lines_are_handed_over_as_they_arrive_not_when_the_reply_is_complete() -> None:
    body = Pieces([b"data: first\n\n", b"data: second\n\n"], hold_after=1)

    async def go() -> None:
        handler = httpx.MockTransport(lambda request: httpx.Response(200, stream=body))
        transport = HttpxTransport(transport=handler)
        async with transport.stream_json("https://api.example.com/s", {}, {}) as stream:
            lines = aiter(stream.lines)
            assert await asyncio.wait_for(anext(lines), 5) == "data: first"
            assert body.sent == 1  # the rest has not even been produced yet
            body.release.set()
            assert [line async for line in lines] == ["", "data: second", ""]

    asyncio.run(go())


def test_stm_1_the_connection_is_closed_however_the_caller_leaves() -> None:
    async def finished() -> Pieces:
        body = Pieces([b"a\n", b"b\n"])
        handler = httpx.MockTransport(lambda request: httpx.Response(200, stream=body))
        async with HttpxTransport(transport=handler).stream_json(
            "https://x.example/s", {}, {}
        ) as s:
            _ = [line async for line in s.lines]
        return body

    async def abandoned() -> Pieces:
        body = Pieces([b"a\n", b"b\n"], hold_after=1)
        handler = httpx.MockTransport(lambda request: httpx.Response(200, stream=body))
        async with HttpxTransport(transport=handler).stream_json(
            "https://x.example/s", {}, {}
        ) as s:
            assert await anext(aiter(s.lines)) == "a"
        return body

    async def cancelled() -> Pieces:
        body = Pieces([b"a\n", b"b\n"], hold_after=1)
        handler = httpx.MockTransport(lambda request: httpx.Response(200, stream=body))

        async def read() -> None:
            async with HttpxTransport(transport=handler).stream_json(
                "https://x.example/s", {}, {}
            ) as s:
                async for _line in s.lines:
                    pass

        work = asyncio.create_task(read())
        await asyncio.sleep(0.1)
        work.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work
        return body

    for scenario in (finished, abandoned, cancelled):
        assert asyncio.run(scenario()).closed, scenario.__name__


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
def test_stm_1_no_reply_is_a_transport_error_that_does_not_echo_the_failure(
    failure: httpx.HTTPError,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure

    with pytest.raises(TransportError) as caught:
        read_lines(httpx.MockTransport(handler))
    assert str(failure) not in str(caught.value)
    assert type(failure).__name__ in str(caught.value)


def test_stm_1_a_connection_that_drops_part_way_is_a_transport_error() -> None:
    class Drops(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"data: ok\n\n"
            raise httpx.ReadError("reset by peer")

    handler = httpx.MockTransport(lambda request: httpx.Response(200, stream=Drops()))
    with pytest.raises(TransportError) as caught:
        read_lines(handler)
    assert "reset by peer" not in str(caught.value)


def test_stm_1_a_redirect_is_returned_as_it_is_and_never_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://elsewhere.example.com/"})

    assert read_lines(httpx.MockTransport(handler))[0] == 302
