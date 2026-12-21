"""Acceptance tests for the real HTTP transport, run offline (docs/PLAN.md, MOD 6)."""

import asyncio
import json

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
