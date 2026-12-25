"""An httpx transport that calls an ASGI app in-process and streams its response as it is sent."""

import asyncio
from collections.abc import AsyncIterator, MutableMapping

import httpx
from starlette.applications import Starlette


class _Body(httpx.AsyncByteStream):
    def __init__(
        self, chunks: asyncio.Queue[bytes | None], stop: asyncio.Event, run: asyncio.Task[None]
    ) -> None:
        self._chunks = chunks
        self._stop = stop
        self._run = run

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while (chunk := await self._chunks.get()) is not None:
            yield chunk

    async def aclose(self) -> None:
        self._stop.set()
        await asyncio.wait({self._run}, timeout=5)


class StreamingAsgi(httpx.AsyncBaseTransport):
    """Unlike httpx's own ASGI transport, a long-lived response can be read while it is open."""

    def __init__(self, app: Starlette, address: str = "10.0.0.5") -> None:
        self._app = app
        self._address = address

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        scope: dict[str, object] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?")[0],
            "query_string": request.url.query,
            "headers": [(k.lower(), v) for k, v in request.headers.raw],
            "client": (self._address, 4000),
            "server": ("server", 80),
            "scheme": request.url.scheme,
        }
        chunks: asyncio.Queue[bytes | None] = asyncio.Queue()
        stop = asyncio.Event()
        started: asyncio.Future[tuple[int, list[tuple[bytes, bytes]]]] = (
            asyncio.get_running_loop().create_future()
        )
        sent = False

        async def receive() -> MutableMapping[str, object]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await stop.wait()
            return {"type": "http.disconnect"}

        async def send(message: MutableMapping[str, object]) -> None:
            if message["type"] == "http.response.start":
                headers = message["headers"]
                assert isinstance(headers, list)
                started.set_result((int(str(message["status"])), headers))  # type: ignore[arg-type]
            elif message["type"] == "http.response.body":
                data = message.get("body", b"")
                assert isinstance(data, bytes)
                if data:
                    chunks.put_nowait(data)
                if not message.get("more_body", False):
                    chunks.put_nowait(None)

        async def run() -> None:
            try:
                await self._app(scope, receive, send)  # type: ignore[arg-type]
            finally:
                chunks.put_nowait(None)

        task = asyncio.create_task(run())
        status, headers = await started
        return httpx.Response(status, headers=headers, stream=_Body(chunks, stop, task))
