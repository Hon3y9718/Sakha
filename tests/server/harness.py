"""A real AgentOS runtime behind the real HTTP app, called in-process (no sockets)."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from agentos.cli.home import prepare_home
from agentos.cli.runtime import Runtime, build_runtime
from agentos.core.approval import Approver
from agentos.core.config import parse_config
from agentos.core.devices import DeviceKind, FailureLimiter
from agentos.core.models import ModelResponse
from agentos.core.secrets import Secret
from agentos.core.time import Timestamp
from agentos.server.app import create_app
from agentos.server.tasks import TaskRunner
from agentos.store.devices import SqliteDeviceStore
from tests.support.approval import ScriptedApprover
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, Streamed, says
from tests.support.transport import FixtureTransport

T0 = 1_766_000_000_000
KEY = "sk-test-0123456789abcdef0123456789"
HANG = Streamed(says("never sent"), (), hang=True)  # a model that never answers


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
    ) -> None:
        self.runtime = runtime
        self.home = home
        self.clock = FixedClock(Timestamp(T0))
        self.devices = SqliteDeviceStore(home / "devices.db", self.clock)
        self.limiter = FailureLimiter(self.clock)
        self.sleeps: list[float] = []
        self.seen: list[str] = []  # every response body except pairing's
        self.address = "10.0.0.5"
        self._app = create_app(
            devices=self.devices,
            runner=wrap(runtime) if wrap else runtime,
            tasks=runtime.tasks,
            audit=runtime.audit,
            user=runtime.user,
            approver=approver or ScriptedApprover(),
            clock=self.clock,
            limiter=self.limiter,
            max_running_tasks=max_running,
            max_body_bytes=max_body,
            sleep=self._sleep,
        )

    async def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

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
    ) -> httpx.Response:
        sent = dict(headers or {})
        if token is not None:
            sent["Authorization"] = f"Bearer {token}"
        transport = httpx.ASGITransport(app=self._app, client=(address or self.address, 4000))
        async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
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
) -> AsyncGenerator[Server]:
    prepare_home(home)
    runtime = await build_runtime(
        parse_config('model = "openai:gpt-test"\n[shell]\nenabled = false\n'),
        home=home,
        user_home=home,
        key=Secret(KEY),
        transport=FixtureTransport(),
        trash=lambda _path: None,
        runner_command=[sys.executable, "-c", "pass"],
    )
    runtime.agent = runtime.agent.with_model(ScriptedModel(*replies))
    server = Server(runtime, home, max_running, max_body, wrap, approver)
    try:
        yield server
    finally:
        runtime.close()
