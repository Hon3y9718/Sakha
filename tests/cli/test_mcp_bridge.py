"""Acceptance tests for `agentos mcp`, the stdio pipe to the server (docs/PLAN.md, CONN 52, 53)."""

import json
import os
import select
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from agentos.cli.mcp import run_mcp
from agentos.cli.startup import Env
from agentos.core.config import parse_config
from agentos.core.devices import DeviceKind
from agentos.core.mcp import REQUESTED_REVISION, Failure, Result, read_message
from tests.server.harness import Server, serving
from tests.support.model import says
from tests.support.terminal import CONFIG, Terminal, configured

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def line(method: str, id_: int | None = None, params: object = None) -> str:
    body: dict[str, object] = {"jsonrpc": "2.0", "method": method}
    if id_ is not None:
        body["id"] = id_
    if params is not None:
        body["params"] = params
    return json.dumps(body)


INITIALIZE = line("initialize", 1, {"protocolVersion": REQUESTED_REVISION})


def terminal(tmp_path: Path, token: str | None, config: str = CONFIG) -> Terminal:
    tmp_path.mkdir(parents=True, exist_ok=True)
    term = configured(tmp_path, config)
    if token is not None:
        term.environ["AGENTOS_CALLER_TOKEN"] = token
    return term


def env_over(term: Terminal, transport: httpx.AsyncBaseTransport) -> Env:
    return replace(term.env(), remote_transport=transport)


class Untouched:
    """Stdin that fails the test if anything reads it."""

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("stdin was read")


def asgi(server: Server) -> httpx.ASGITransport:
    return httpx.ASGITransport(app=server.app)


def refusing(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500)


async def test_conn_52_each_line_goes_to_the_server_and_only_protocol_comes_back(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "srv", says("x"), approvals=True) as s:
        token = s.pair_directly("robot", DeviceKind.CLIENT)
        term = terminal(tmp_path / "me", token)
        lines = [
            INITIALIZE,
            line("notifications/initialized"),
            "",
            line("tools/list", 2),
            line("tools/call", 3, {"name": "run_task", "arguments": {"prompt": "go"}}),
            line("ping", 4),
        ]
        assert await run_mcp(env_over(term, asgi(s)), lines) == 0
        replies = [read_message(o.encode()) for o in term.out]
        assert [r.id for r in replies if isinstance(r, Result)] == [1, 2, 3, 4]
        assert all(isinstance(r, Result) for r in replies)
        assert all("\n" not in o for o in term.out)
        assert "waits for the user's yes" in term.out[2]
        assert term.err == []
        events = [(e.kind, e.detail) for e in s.runtime.audit.without_task()]
        assert token not in json.dumps(events) + "".join(s.seen)


async def test_conn_52_a_message_the_server_refuses_comes_back_as_a_protocol_error(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "srv") as s:
        term = terminal(tmp_path / "me", s.pair_directly("robot", DeviceKind.CLIENT))
        assert await run_mcp(env_over(term, asgi(s)), [line("tools/list", 7)]) == 0
        (reply,) = (read_message(o.encode()) for o in term.out)
        assert isinstance(reply, Failure)
        assert reply.id == 7


async def test_conn_52_a_server_that_answers_badly_gives_the_caller_an_error_for_its_request(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/me":
            return httpx.Response(200, json={"name": "robot", "kind": "client"})
        return httpx.Response(500, text="<html>oops</html>")

    term = terminal(tmp_path, "tok")
    assert await run_mcp(env_over(term, httpx.MockTransport(handler)), [INITIALIZE]) == 0
    (reply,) = (read_message(o.encode()) for o in term.out)
    assert isinstance(reply, Failure)
    assert reply.id == 1
    assert "oops" not in term.out[0]


async def test_conn_53_without_a_token_it_says_so_and_reads_nothing(tmp_path: Path) -> None:
    term = terminal(tmp_path, None)
    transport = httpx.MockTransport(refusing)
    assert await run_mcp(env_over(term, transport), Untouched()) == 1
    assert term.out == []
    assert "AGENTOS_CALLER_TOKEN" in "".join(term.err)


async def test_conn_53_a_device_token_a_wrong_token_or_no_server_each_stop_it_before_stdin(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "srv") as s:
        for number, token in enumerate((s.pair_directly("phone"), "not-a-token")):
            term = terminal(tmp_path / f"me{number}", token)
            assert await run_mcp(env_over(term, asgi(s)), Untouched()) == 1
            assert term.out == []
            assert len(term.err) == 1
            assert token not in term.printed

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    term = terminal(tmp_path / "down", "secret-token")
    assert await run_mcp(env_over(term, httpx.MockTransport(down)), Untouched()) == 1
    assert len(term.err) == 1
    assert "secret-token" not in term.printed


async def test_conn_53_the_server_address_must_be_this_computer_or_a_private_network(
    tmp_path: Path,
) -> None:
    config = CONFIG + '[mcp]\nserver = "http://example.com:8765"\n'
    term = terminal(tmp_path, "tok", config)
    seen: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(500)

    assert await run_mcp(env_over(term, httpx.MockTransport(spy)), Untouched()) == 1
    assert seen == []
    assert "plain http" in "".join(term.err)


def test_conn_53_the_server_address_is_this_computer_by_default_and_can_be_set() -> None:
    model = 'model = "ollama:llama3:8b"\n'
    assert parse_config(model).mcp.server == "http://127.0.0.1:8765"
    custom = parse_config(model + '[mcp]\nserver = "http://10.0.0.5:9000"\n')
    assert custom.mcp.server == "http://10.0.0.5:9000"


def test_conn_52_mcp_takes_no_arguments_and_has_help(tmp_path: Path) -> None:
    term = terminal(tmp_path, None)
    assert term.run("mcp", "extra") == 2
    assert "mcp takes no arguments" in term.printed
    again = terminal(tmp_path / "again", None)
    assert again.run("mcp", "--help") == 0
    assert "AGENTOS_CALLER_TOKEN" in again.printed


def test_conn_52_an_answer_reaches_a_pipe_reader_before_stdin_closes(tmp_path: Path) -> None:
    class Stub(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._send(b'{"kind": "client"}')

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self._send(b'{"jsonrpc": "2.0", "id": 1, "result": {}}')

        def _send(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

    stub = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    home.mkdir()
    config = CONFIG + f'[mcp]\nserver = "http://127.0.0.1:{stub.server_port}"\n'
    (home / "config.toml").write_text(config)
    env = {
        "PATH": os.environ["PATH"],
        "AGENTOS_HOME": str(home),
        "AGENTOS_CALLER_TOKEN": "tok",
        "PYTHONUNBUFFERED": "",
    }
    bridge = subprocess.Popen(
        [sys.executable, "-c", "from agentos.cli import main; raise SystemExit(main())", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        text=True,
    )
    try:
        assert bridge.stdin is not None
        assert bridge.stdout is not None
        bridge.stdin.write(INITIALIZE + "\n")
        bridge.stdin.flush()
        ready, _, _ = select.select([bridge.stdout], [], [], 10)
        assert ready, "no answer arrived while stdin was still open"
        assert '"result"' in bridge.stdout.readline()
    finally:
        bridge.kill()
        bridge.wait()
        stub.shutdown()
