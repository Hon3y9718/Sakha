"""A scripted HTTP transport: replays one recorded reply and remembers what was sent."""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

from agentos.core.jsonvalue import JsonObject
from agentos.models.http import HttpResponse, HttpStream, TransportError


@dataclass(frozen=True)
class Sent:
    """One request as it left the adapter."""

    url: str
    headers: Mapping[str, str]
    body: JsonObject


class FixtureTransport:
    """An `HttpTransport` that answers with a fixed status and body, or fails like a network."""

    def __init__(self, status: int = 200, reply: str = "", fails: bool = False) -> None:
        self._response = HttpResponse(status, reply)
        self._fails = fails
        self.sent: list[Sent] = []

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        self.sent.append(Sent(url, dict(headers), body))
        if self._fails:
            raise TransportError("no route to the server")
        return self._response

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        raise AssertionError("this test did not expect a streamed request")
        yield


def sse(*events: str | JsonObject, done: bool = False) -> list[str]:
    """Lines of a server-sent stream: one `data:` event per item, a blank line after each."""
    lines: list[str] = []
    for event in events:
        lines += [f"data: {event if isinstance(event, str) else json.dumps(event)}", ""]
    if done:
        lines += ["data: [DONE]", ""]
    return lines


class StreamingTransport:
    """An `HttpTransport` that streams scripted lines and remembers how the stream ended.

    `pause_after` stops the stream after that many lines until `go` is set; `fail_after` raises
    `TransportError` after that many lines.
    """

    def __init__(
        self,
        lines: list[str],
        status: int = 200,
        *,
        pause_after: int | None = None,
        fail_after: int | None = None,
        fails_to_connect: bool = False,
    ) -> None:
        self._lines = lines
        self._status = status
        self._pause_after = pause_after
        self._fail_after = fail_after
        self._fails_to_connect = fails_to_connect
        self.go = asyncio.Event()
        self.sent: list[Sent] = []
        self.opened = 0
        self.closed = 0
        self.delivered = 0

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        raise AssertionError("this test expected a streamed request")

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        self.sent.append(Sent(url, dict(headers), body))
        if self._fails_to_connect:
            raise TransportError("no route to the server")
        self.opened += 1
        try:
            yield HttpStream(self._status, self._deliver())
        finally:
            self.closed += 1

    async def _deliver(self) -> AsyncIterator[str]:
        for number, line in enumerate(self._lines):
            if number == self._fail_after:
                raise TransportError("the connection dropped")
            if number == self._pause_after:
                await self.go.wait()
            self.delivered += 1
            yield line
        if self._fail_after == len(self._lines):
            raise TransportError("the connection dropped")


class StreamingSequence(StreamingTransport):
    """Streams the first script on the first call, the second on the next, the last on after."""

    def __init__(self, *scripts: list[str], **kind: object) -> None:
        super().__init__(scripts[0], **kind)  # type: ignore[arg-type]
        self._scripts = list(scripts)

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        self._lines = self._scripts.pop(0) if len(self._scripts) > 1 else self._scripts[0]
        async with super().stream_json(url, headers, body) as stream:
            yield stream
