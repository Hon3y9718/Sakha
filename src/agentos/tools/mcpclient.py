"""The one MCP client every outside server uses, over a transport (stdio or HTTP).

It speaks JSON-RPC 2.0 to one server: initialize, list tools, call a tool. It never retries a
request, refuses what a server asks of AgentOS (except a question the caller allowed), and never
echoes a header, a variable or a secret. After a failure the connection is closed for good; the
caller starts a fresh one.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable, Generator
from types import TracebackType
from typing import Protocol, Self

from agentos.core.connectors import McpTool
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.mcp import (
    ACCEPTED_REVISIONS,
    REQUESTED_REVISION,
    Failure,
    McpWriteError,
    Message,
    Notification,
    ProtocolError,
    Request,
    Result,
    read_message,
    write_message,
)
from agentos.tools.runner import RunnerError, RunnerSession

CLIENT_NAME = "agentos"
CLIENT_VERSION = "1"
MESSAGE_CHARS = 300
MAX_LIST_PAGES = 50
CANCEL_SECS = 1.0  # most time spent telling a server that a call was given up
METHOD_NOT_FOUND = -32601

type Reported = Callable[[str], Awaitable[None]]
type Elicit = Callable[[JsonValue], Awaitable[JsonObject]]


class McpClientError(Exception):
    """The server could not be reached, broke the protocol, took too long or reported an error."""


class McpRateLimited(McpClientError):
    """The server asked AgentOS to slow down; the connection is still good."""

    def __init__(self, retry_after: float | None) -> None:
        super().__init__("the server is limiting requests")
        self.retry_after = retry_after


class Transport(Protocol):
    """One way to reach a server: send one message, receive messages, close."""

    async def send(self, data: bytes) -> None:
        """Sends one message; raises `McpClientError` if it cannot be sent."""
        ...

    async def receive(self) -> bytes:
        """The next message from the server; raises `McpClientError` when the server is gone."""
        ...

    def use_revision(self, revision: str) -> None:
        """Called once the server has agreed to a protocol revision."""
        ...

    async def close(self) -> None:
        """Ends the connection and everything behind it. Safe to repeat."""
        ...


class StdioTransport:
    """A server program kept running in the sandbox: one JSON message per line."""

    def __init__(self, session: RunnerSession) -> None:
        self._session = session
        self._lines: AsyncIterator[str] = session.lines()

    async def send(self, data: bytes) -> None:
        try:
            await self._session.send(data.decode())
        except RunnerError:
            raise McpClientError("the server cannot be written to") from None

    async def receive(self) -> bytes:
        try:
            return (await anext(self._lines)).encode()
        except StopAsyncIteration:
            raise McpClientError("the server stopped") from None

    def use_revision(self, revision: str) -> None:
        pass  # a program on stdio has no per-message header

    async def close(self) -> None:
        await self._session.stop()


def _safe(text: str) -> str:
    return escape_for_display(text)[:MESSAGE_CHARS]


class McpClient:
    """A connection to one server. Use `connect` to get one."""

    def __init__(
        self,
        transport: Transport,
        timeout: float,
        elicit: Elicit | None,
        on_refused: Reported,
        on_tools_changed: Callable[[], Awaitable[None]],
    ) -> None:
        self._transport = transport
        self._timeout = timeout
        self._elicit = elicit
        self._on_refused = on_refused
        self._on_tools_changed = on_tools_changed
        self._lock = asyncio.Lock()
        self._next_id = 0
        self._closed = False
        self.revision = ""
        self.server_name = ""
        self.server_version = ""

    @classmethod
    async def connect(
        cls,
        transport: Transport,
        *,
        timeout: float,
        elicit: Elicit | None = None,
        on_refused: Reported,
        on_tools_changed: Callable[[], Awaitable[None]],
    ) -> Self:
        """Shakes hands with the server, or closes the transport and raises `McpClientError`.

        `elicit` is given only for a server the user allowed to ask questions: it gets the
        question's params and returns the JSON result to send back, and it must limit its own
        waiting (the call's time limit does not run while it waits). `on_refused` is told the
        method of every request refused. `on_tools_changed` is told of a changed tool list.
        """
        client = cls(transport, timeout, elicit, on_refused, on_tools_changed)
        capabilities: JsonObject = {}
        if elicit is not None:
            capabilities["elicitation"] = {"form": {}, "url": {}}
        try:
            info = await client._request(
                "initialize",
                {
                    "protocolVersion": REQUESTED_REVISION,
                    "capabilities": capabilities,
                    "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
                },
            )
            revision = info.get("protocolVersion")
            if not isinstance(revision, str) or revision not in ACCEPTED_REVISIONS:
                shown = _safe(revision) if isinstance(revision, str) else "none"
                raise McpClientError(
                    f"the server speaks protocol revision {shown}, which AgentOS does not accept"
                )
            client.revision = revision
            transport.use_revision(revision)
            server = info.get("serverInfo")
            if isinstance(server, dict):
                name, version = server.get("name"), server.get("version")
                client.server_name = _safe(name) if isinstance(name, str) else ""
                client.server_version = _safe(version) if isinstance(version, str) else ""
            await client._send(Notification("notifications/initialized"))
        except McpClientError:
            await client.close()
            raise
        return client

    async def list_tools(self) -> tuple[McpTool, ...]:
        """Every tool the server lists, following its page cursors."""
        tools: list[McpTool] = []
        cursor: JsonValue = None
        for _ in range(MAX_LIST_PAGES):
            result = await self._request("tools/list", {} if cursor is None else {"cursor": cursor})
            page = result.get("tools")
            if not isinstance(page, list):
                raise await self._broken("the server sent a tool list that was not understood")
            tools.extend([await self._tool(item) for item in page])
            cursor = result.get("nextCursor")
            if cursor is None:
                return tuple(tools)
            if not isinstance(cursor, str):
                raise await self._broken("the server sent a tool list that was not understood")
        raise await self._broken("the server's tool list has too many pages")

    async def _tool(self, item: JsonValue) -> McpTool:
        if isinstance(item, dict):
            name = item.get("name")
            description = item.get("description", "")
            annotations = item.get("annotations", {})
            if (
                isinstance(name, str)
                and isinstance(description, str)
                and isinstance(annotations, dict)
            ):
                return McpTool(name, description, item.get("inputSchema"), annotations)
        raise await self._broken("the server sent a tool list that was not understood")

    async def call_tool(self, name: str, arguments: JsonObject) -> JsonObject:
        """Calls one tool once and returns the server's result object as it came.

        Raises `McpClientError` if the server answers with a protocol error or the call fails.
        """
        return await self._request("tools/call", {"name": name, "arguments": arguments})

    async def close(self) -> None:
        """Ends the connection; a stdio server gets 2 seconds to stop, then its group is killed."""
        if not self._closed:
            self._closed = True
            await self._transport.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    async def _broken(self, reason: str) -> McpClientError:
        """Closes the connection for good and gives the error to raise."""
        await self.close()
        return McpClientError(reason)

    def _encode(self, message: Message) -> bytes:
        try:
            return write_message(message)
        except McpWriteError:
            raise McpClientError("the message is too big to send") from None

    async def _send(self, message: Message) -> None:
        await self._transport.send(self._encode(message))

    async def _receive(self) -> Message:
        data = await self._transport.receive()
        message = read_message(data)
        if isinstance(message, ProtocolError):
            raise McpClientError(f"the server sent a message that is not valid: {message.message}")
        return message

    async def _request(self, method: str, params: JsonObject) -> JsonObject:
        """Sends one request and waits for its answer; any failure of the connection closes it."""
        async with self._lock:
            if self._closed:
                raise McpClientError("the server connection is closed")
            self._next_id += 1
            request_id = self._next_id
            data = self._encode(Request(request_id, method, params))
            try:
                async with asyncio.timeout(self._timeout) as limit:
                    await self._transport.send(data)
                    answer = await self._answer(request_id, limit)
            except TimeoutError:
                await self._give_up(request_id)
                raise McpClientError("the server did not answer in time") from None
            except McpRateLimited:
                raise  # nothing is half sent or read, so the connection stays
            except McpClientError:
                await self.close()
                raise
        if isinstance(answer, Failure):
            raise McpClientError(f"the server reported an error: {_safe(answer.message)}")
        if not isinstance(answer.result, dict):
            raise await self._broken("the server sent a result that is not an object")
        return answer.result

    async def _answer(self, request_id: int, limit: asyncio.Timeout) -> Result | Failure:
        while True:
            message = await self._receive()
            match message:
                case Result() | Failure():
                    if message.id != request_id:
                        raise McpClientError("the server answered a different request")
                    return message
                case Request():
                    await self._reply_to(message, limit)
                case Notification(method="notifications/tools/list_changed"):
                    await self._on_tools_changed()
                case Notification():
                    pass  # any other notification starts nothing

    async def _reply_to(self, request: Request, limit: asyncio.Timeout) -> None:
        """Answers a request from the server: a ping, an allowed question, or a refusal."""
        if request.method == "ping":
            await self._send(Result(request.id, {}))
        elif request.method == "elicitation/create" and self._elicit is not None:
            with _paused(limit):
                result = await self._elicit(request.params)
            await self._send(Result(request.id, result))
        else:
            await self._on_refused(request.method)
            await self._send(Failure(request.id, METHOD_NOT_FOUND, "method not supported"))

    async def _give_up(self, request_id: int) -> None:
        """Tells the server the call is abandoned, then closes the connection."""
        with contextlib.suppress(McpClientError, TimeoutError):
            async with asyncio.timeout(CANCEL_SECS):
                await self._send(
                    Notification(
                        "notifications/cancelled",
                        {"requestId": request_id, "reason": "timed out"},
                    )
                )
        await self.close()


@contextlib.contextmanager
def _paused(limit: asyncio.Timeout) -> Generator[None]:
    """Stops a call's time limit while the user is being asked a question."""
    loop = asyncio.get_running_loop()
    left = max((limit.when() or loop.time()) - loop.time(), 0)
    limit.reschedule(None)
    try:
        yield
    finally:
        limit.reschedule(loop.time() + left)
