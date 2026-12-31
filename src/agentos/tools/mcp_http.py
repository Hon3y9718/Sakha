"""The streamable-HTTP transport for the MCP client: one https address, no redirects, no OAuth."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Mapping
from typing import Protocol

import httpx

from agentos.core.mcp import MAX_MESSAGE_BYTES
from agentos.core.models import ModelError
from agentos.models.sse import sse_events
from agentos.tools.mcpclient import McpClientError, McpRateLimited

QUEUE_MESSAGES = 256  # messages held for a slow reader before the connection is made to wait
MAX_SESSION_ID_CHARS = 512
CLOSE_SECS = 2.0
_ACCEPT = "application/json, text/event-stream"


class BearerSource(Protocol):
    """Where a server's bearer token comes from when the user signs in rather than pastes a key."""

    async def token(self) -> str:
        """The token to send now; renewed first if it has run out."""
        ...

    async def renew(self) -> str:
        """A new token, because the server refused the one in use."""
        ...


class _TooBig(Exception):
    pass


async def _lines(reply: httpx.Response) -> AsyncIterator[str]:
    """The lines of an event stream, never holding more than one message's worth of bytes."""
    pending = b""
    async for chunk in reply.aiter_bytes():
        pending += chunk
        *whole, pending = pending.split(b"\n")
        for line in whole:
            if len(line) > MAX_MESSAGE_BYTES:
                raise _TooBig
            yield line.decode(errors="replace")
        if len(pending) > MAX_MESSAGE_BYTES:
            raise _TooBig
    if pending:
        yield pending.decode(errors="replace")


async def _body(reply: httpx.Response) -> bytes:
    body = b""
    async for chunk in reply.aiter_bytes():
        body += chunk
        if len(body) > MAX_MESSAGE_BYTES:
            raise _TooBig
    return body


def _retry_after(reply: httpx.Response) -> float | None:
    """The seconds the server asked for in whole seconds; a date or anything else counts as none."""
    value = reply.headers.get("retry-after", "")
    return float(value) if value.isascii() and value.isdecimal() else None


class HttpTransport:
    """A remote server at one https address.

    A message is sent as one POST whose reply (a JSON body or an event stream) is read in the
    background and handed out by `receive`. The session id the server gives is kept in memory only.
    """

    def __init__(
        self,
        name: str,
        url: str,
        headers: Mapping[str, str],
        *,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
        bearer: BearerSource | None = None,
    ) -> None:
        """`headers` carry the secrets and are never shown; `name` is the connector's name.

        With `bearer`, each message carries its token, renewed once if the server answers 401.
        """
        parsed = httpx.URL(url)
        if parsed.scheme != "https" or not parsed.host or parsed.userinfo:
            raise McpClientError("a remote server needs an https address with no user name")
        self._name = name
        self._url = url
        self._headers = dict(headers)
        self._bearer = bearer
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)
        self._queue = asyncio.Queue[bytes | McpClientError](QUEUE_MESSAGES)
        self._tasks = set[asyncio.Task[None]]()
        self._session_id: str | None = None
        self._revision: str | None = None
        self._closed = False

    def use_revision(self, revision: str) -> None:
        self._revision = revision

    async def send(self, data: bytes) -> None:
        """Posts one message and waits for the reply's headers; the body is read after."""
        if self._closed:
            raise McpClientError("the server connection is closed")
        token = await self._bearer.token() if self._bearer else None
        reply = await self._post(data, token)
        if reply.status_code == 401 and self._bearer is not None:
            await reply.aclose()
            reply = await self._post(data, await self._bearer.renew())
            if reply.status_code == 401:
                await reply.aclose()
                raise McpClientError("Google refused the sign-in; run `agentos connect google`")
        try:
            kind = self._check(reply)
        except McpClientError:
            await reply.aclose()
            raise
        if kind is None:
            await reply.aclose()
            return
        task = asyncio.create_task(self._read(reply, kind))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _post(self, data: bytes, token: str | None) -> httpx.Response:
        request = self._client.build_request(
            "POST", self._url, content=data, headers=self._request_headers(token)
        )
        try:
            return await self._client.send(request, stream=True)
        except httpx.HTTPError as error:
            raise McpClientError(f"no reply from the server ({type(error).__name__})") from None

    async def receive(self) -> bytes:
        item = await self._queue.get()
        if isinstance(item, McpClientError):
            raise item
        return item

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in self._tasks:
            task.cancel()
        if self._session_id is not None:
            # the server may refuse to end the session; either way it is over for us
            with contextlib.suppress(httpx.HTTPError, TimeoutError):
                async with asyncio.timeout(CLOSE_SECS):
                    token = await self._bearer.token() if self._bearer else None
                    await self._client.delete(self._url, headers=self._request_headers(token))
        await self._client.aclose()

    def _request_headers(self, token: str | None) -> dict[str, str]:
        headers = {**self._headers, "Accept": _ACCEPT, "Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if self._revision is not None:
            headers["MCP-Protocol-Version"] = self._revision
        if self._session_id is not None:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _check(self, reply: httpx.Response) -> str | None:
        """The kind of body to read, or None when the server sent none; raises if it refused."""
        status = reply.status_code
        if status in (401, 403):
            raise McpClientError(
                f"the server refused the token; run `agentos connectors secret {self._name}`"
            )
        if status == 429:
            raise McpRateLimited(_retry_after(reply))
        if not 200 <= status < 300:
            raise McpClientError(f"the server answered with status {status}")
        self._keep_session(reply)
        if status == 202:
            return None
        kind = reply.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind not in ("application/json", "text/event-stream"):
            raise McpClientError("the server answered with something that is not a message")
        return kind

    async def _read(self, reply: httpx.Response, kind: str) -> None:
        try:
            if kind == "application/json":
                await self._queue.put(await _body(reply))
                return
            got = False
            async for event in sse_events(_lines(reply)):
                if not event:
                    continue  # the server's opening event has an id and no data
                await self._queue.put(event.encode())
                got = True
            if not got:
                raise McpClientError("the server's reply held no message")
        except httpx.HTTPError as error:
            await self._queue.put(McpClientError(f"the reply failed ({type(error).__name__})"))
        except _TooBig, ModelError:
            await self._queue.put(McpClientError("the server sent a message over the size limit"))
        except McpClientError as error:
            await self._queue.put(error)
        finally:
            await reply.aclose()

    def _keep_session(self, reply: httpx.Response) -> None:
        given = reply.headers.get("mcp-session-id")
        if given is None or self._session_id is not None:
            return
        if (
            not given.isascii()
            or not given.isprintable()
            or " " in given
            or len(given) > MAX_SESSION_ID_CHARS
        ):
            raise McpClientError("the server gave a session id that is not valid")
        self._session_id = given
