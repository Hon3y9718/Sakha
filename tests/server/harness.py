"""A real AgentOS runtime behind the real HTTP app, called in-process (no sockets)."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncGenerator, Callable, Mapping, MutableMapping
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from starlette.applications import Starlette

from agentos.cli.home import prepare_home
from agentos.cli.runtime import Runtime, build_runtime
from agentos.core.approval import Approver
from agentos.core.config import parse_config
from agentos.core.devices import DeviceKind, FailureLimiter
from agentos.core.models import ModelResponse
from agentos.core.pending import PendingApprovals
from agentos.core.secrets import Secret
from agentos.core.time import Timestamp
from agentos.server.app import create_app
from agentos.server.events import KEEPALIVE_SECONDS
from agentos.server.tasks import TaskRunner
from agentos.store.devices import SqliteDeviceStore
from agentos.web.guard import WebSettings
from tests.support.approval import ScriptedApprover
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, Streamed, says
from tests.support.transport import FixtureTransport

T0 = 1_766_000_000_000
KEY = "sk-test-0123456789abcdef0123456789"
HANG = Streamed(says("never sent"), (), hang=True)  # a model that never answers


class EventStream:
    """One open `GET /events` call, driven by hand because the HTTP client waits for the end."""

    def __init__(
        self,
        app: object,
        token: str | None,
        last_event_id: str | None,
        address: str,
        path: str = "/events",
        headers: Mapping[str, str] | None = None,
    ) -> None:
        target, _, query = path.partition("?")
        extra = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        raw = [*([(b"authorization", f"Bearer {token}".encode())] if token else []), *extra]
        if last_event_id is not None:
            raw.append((b"last-event-id", last_event_id.encode()))
        self._scope: dict[str, object] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "path": target,
            "raw_path": target.encode(),
            "query_string": query.encode(),
            "headers": raw,
            "client": (address, 4000),
            "server": ("server", 80),
            "scheme": "http",
        }
        self.status = 0
        self.headers: dict[str, str] = {}
        self.frames: asyncio.Queue[str] = asyncio.Queue()
        self._disconnect = asyncio.Event()
        self.reading = asyncio.Event()  # cleared by a test to make this reader slow
        self.reading.set()
        self._app = app
        self._run: asyncio.Task[None] | None = None

    async def open(self) -> EventStream:
        self._run = asyncio.create_task(self._serve())
        while self.status == 0:
            await asyncio.sleep(0)
        return self

    async def _serve(self) -> None:
        async def receive() -> MutableMapping[str, object]:
            await self._disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message: MutableMapping[str, object]) -> None:
            if message["type"] == "http.response.start":
                self.status = int(str(message["status"]))
                raw = message["headers"]
                assert isinstance(raw, list)
                self.headers = {bytes(k).decode(): bytes(v).decode() for k, v in raw}  # type: ignore[misc]
            elif message["type"] == "http.response.body":
                await self.reading.wait()
                body = message.get("body", b"")
                assert isinstance(body, bytes)
                if body:
                    self.frames.put_nowait(body.decode())

        await self._app(self._scope, receive, send)  # type: ignore[operator]

    async def next(self) -> str:
        """The next chunk the server sent."""
        return await asyncio.wait_for(self.frames.get(), timeout=5)

    async def next_event(self) -> dict[str, object]:
        """The next real event as `{"id", "event", "data"}`, skipping keep-alive comments."""
        while True:
            frame = await self.next()
            if frame.startswith(":"):
                continue
            fields = dict(line.split(": ", 1) for line in frame.strip().split("\n"))
            return {
                "id": fields.get("id"),
                "event": fields["event"],
                "data": json.loads(fields["data"]),
            }

    async def closed(self) -> bool:
        """Whether the server ended the stream, waiting a moment for it to do so."""
        assert self._run is not None
        done, _ = await asyncio.wait({self._run}, timeout=5)
        return bool(done)

    async def close(self) -> None:
        """The client goes away."""
        self._disconnect.set()
        if self._run is not None:
            await asyncio.wait({self._run}, timeout=5)


class Server:
    """What a test needs: calls into the app and the pieces behind it."""

    def __init__(
        self,
        runtime: Runtime,
        home: Path,
        max_running: int,
        max_body: int,
        wrap: Callable[[Runtime], TaskRunner] | None = None,
        approver: Approver | None = None,
        pending: PendingApprovals | None = None,
        options: Mapping[str, object] | None = None,
        with_logs: bool = False,
    ) -> None:
        self.runtime = runtime
        self.home = home
        self.clock = FixedClock(Timestamp(T0))
        self.devices = SqliteDeviceStore(home / "devices.db", self.clock)
        self.limiter = FailureLimiter(self.clock)
        self.sleeps: list[float] = []
        self.seen: list[str] = []  # every response body except pairing's
        self.address = "10.0.0.5"
        self.ticks: asyncio.Queue[None] = asyncio.Queue()  # lets a test fire one keep-alive wait
        self.pending = pending
        web = (options or {}).get("web")  # a web app refuses a request with no `Host`
        self._host = {"Host": f"{web.host}:{web.port}"} if isinstance(web, WebSettings) else {}
        self._app = create_app(
            devices=self.devices,
            runner=wrap(runtime) if wrap else runtime,
            tasks=runtime.tasks,
            audit=runtime.audit,
            user=runtime.user,
            redactor=runtime.redactor,
            approver=approver or (None if pending else ScriptedApprover()),
            pending=pending,
            clock=self.clock,
            limiter=self.limiter,
            max_running_tasks=max_running,
            max_body_bytes=max_body,
            sleep=self._sleep,
            logs=runtime.logs.handler if with_logs and runtime.logs else None,
            **(options or {}),  # type: ignore[arg-type]
        )

    @property
    def app(self) -> Starlette:
        """The HTTP app itself, for a client that talks to it in-process."""
        return self._app

    async def _sleep(self, seconds: float) -> None:
        if seconds == KEEPALIVE_SECONDS:
            await self.ticks.get()
            return
        self.sleeps.append(seconds)

    async def stream(
        self,
        token: str | None,
        last_event_id: str | None = None,
        path: str = "/events",
        headers: Mapping[str, str] | None = None,
    ) -> EventStream:
        """Opens `GET /events` (or another path) and returns once the response has started."""
        stream = EventStream(self._app, token, last_event_id, self.address, path, headers)
        return await stream.open()

    def pair_directly(self, name: str, kind: DeviceKind = DeviceKind.DEVICE) -> str:
        """Pairs through the store, as `agentos devices add` and the pairing call would."""
        paired = self.devices.redeem_code(self.devices.create_pairing_code(name, kind))
        assert paired is not None
        return paired.token

    async def request(
        self,
        method: str,
        url: str,
        token: str | None = None,
        *,
        address: str | None = None,
        json: object = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        scheme: str = "http",
    ) -> httpx.Response:
        sent = {**self._host, **(headers or {})}
        if token is not None:
            sent["Authorization"] = f"Bearer {token}"
        transport = httpx.ASGITransport(app=self._app, client=(address or self.address, 4000))
        async with httpx.AsyncClient(transport=transport, base_url=f"{scheme}://server") as client:
            response = await client.request(method, url, headers=sent, json=json, content=content)
        if url != "/pair":
            self.seen.append(response.text)
        return response

    async def send(self, token: str, text: str) -> str:
        """Sends a task and returns its id."""
        response = await self.request("POST", "/tasks", token, json={"text": text})
        assert response.status_code == 202, response.text
        return str(response.json()["id"])

    async def ended(self, token: str, task_id: str) -> dict[str, object]:
        """Waits for the task to end and returns what the API says about it."""
        for _ in range(500):
            body = (await self.request("GET", f"/tasks/{task_id}", token)).json()
            if body["status"] != "running":
                return body
            await asyncio.sleep(0.01)
        raise AssertionError("the task never ended")


@asynccontextmanager
async def serving(
    home: Path,
    *replies: ModelResponse | Streamed,
    max_running: int = 2,
    max_body: int = 4096,
    wrap: Callable[[Runtime], TaskRunner] | None = None,
    approver: Approver | None = None,
    approvals: bool = False,
    pending: PendingApprovals | None = None,
    allowed: Path | None = None,
    options: Mapping[str, object] | None = None,
    with_logs: bool = False,
) -> AsyncGenerator[Server]:
    prepare_home(home)
    runtime = await build_runtime(
        parse_config(
            'model = "openai:gpt-test"\n'
            + (f'[files]\nallowed = ["{allowed}"]\n' if allowed else "")
            + "[shell]\nenabled = false\n"
        ),
        home=home,
        user_home=home,
        key=Secret(KEY),
        transport=FixtureTransport(),
        trash=lambda _path: None,
        runner_command=[sys.executable, "-c", "pass"],
    )
    runtime.agent = runtime.agent.with_model(ScriptedModel(*replies))
    server = Server(
        runtime,
        home,
        max_running,
        max_body,
        wrap,
        approver,
        pending or (PendingApprovals() if approvals else None),
        options,
        with_logs,
    )
    try:
        yield server
    finally:
        runtime.close()


async def yes_to_start(server: Server, device: str) -> None:
    """A paired device says yes to the oldest client task waiting to start."""
    for _ in range(500):
        found = (await server.request("GET", "/approvals", device)).json()["approvals"]
        waiting = [a for a in found if a["tool"] == "start_client_task"]
        if waiting:
            body = {"answer": "approve", "channel": "desktop"}
            await server.request("POST", f"/approvals/{waiting[0]['id']}", device, json=body)
            return
        await asyncio.sleep(0.01)
    raise AssertionError("no client task waited to start")
