"""The one way model adapters talk HTTP, behind a small interface so tests need no network."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import httpx

from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ModelError


class TransportError(Exception):
    """The server could not be reached, or did not answer in time."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """What came back: the status and the body text, whatever the status."""

    status: int
    body: str


class HttpTransport(Protocol):
    """Sends one JSON POST and returns the reply."""

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        """Raises `TransportError` if there is no reply; a 4xx or 5xx is still a reply."""
        ...


class HttpxTransport:
    """An `HttpTransport` over httpx. Redirects are not followed, so a key is never re-sent."""

    def __init__(
        self, timeout: float = 60.0, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._timeout = timeout
        self._transport = transport

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                reply = await client.post(url, headers=dict(headers), json=body)
        except httpx.HTTPError as error:
            raise TransportError(f"no reply from the server ({type(error).__name__})") from None
        return HttpResponse(reply.status_code, reply.text)


async def send_json(
    transport: HttpTransport, url: str, headers: Mapping[str, str], body: JsonObject
) -> str:
    """Sends the request and returns the reply text, or raises a `ModelError` of the right kind.

    No error message repeats the provider's reply or the key.
    """
    try:
        reply = await transport.post_json(url, headers, body)
    except TransportError as error:
        raise ModelError("transport", str(error)) from None
    # Gemini answers a bad key with 400, and no other provider sends this text.
    if reply.status in (401, 403) or (reply.status == 400 and "API_KEY_INVALID" in reply.body):
        raise ModelError("auth", "the provider rejected the key")
    if reply.status == 429:
        raise ModelError("rate_limited", "the provider is limiting requests")
    if not 200 <= reply.status < 300:
        raise ModelError("http", f"the provider answered with status {reply.status}")
    return reply.body
