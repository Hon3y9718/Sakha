"""Acceptance tests for `agentos serve` (docs/PLAN.md, SRV 1, 21, 24 to 27)."""

import asyncio
import contextlib
import logging
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from agentos.cli.home import DATABASE_NAME, prepare_home
from agentos.cli.runtime import StartupError, build_runtime
from agentos.cli.serve import TaskTracker, check_listen, recover_crashed_tasks, serve, sweep_daily
from agentos.core.config import parse_config
from agentos.core.derived import DerivedSource
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId, UserId
from agentos.core.pending import PendingApprovals
from agentos.core.pricing import DAY_MS, SpendMeter
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled, Channel, Failed, Running, Succeeded, Task, UserCommand
from agentos.core.time import SystemClock, Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from agentos.store.logs import SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore
from tests.server.harness import HANG, KEY, serving
from tests.support.approval import ScriptedApprover
from tests.support.clock import FakeSleep, FixedClock
from tests.support.model import says
from tests.support.reporter import RecordingReporter
from tests.support.terminal import FIXTURES, configured
from tests.support.transport import FixtureTransport

ROOT = Path(__file__).resolve().parents[2]
PRICED = 'model = "openai:gpt-test"\n[shell]\nenabled = false\n'


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# SRV 27: no root


def test_srv_27_it_refuses_to_run_as_root_with_one_line_and_starts_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert serve(term.env(), 0) == 1
    assert len(term.err) == 1
    assert "root" in term.err[0]
    assert list(term.agentos.glob("*.db")) == []


# SRV 24: the address


@pytest.mark.parametrize("listen", ["0.0.0.0", "8.8.8.8", "::", "example.com", "127.0.0.1%lo"])
def test_srv_24_an_address_that_is_not_private_is_refused_with_the_reason(listen: str) -> None:
    with pytest.raises(StartupError) as caught:
        check_listen(listen)
    assert "not allowed" in str(caught.value)


@pytest.mark.parametrize("listen", ["127.0.0.1", "100.64.0.9", "10.1.2.3", "192.168.0.4", "::1"])
def test_srv_24_loopback_tailscale_and_private_addresses_are_allowed(listen: str) -> None:
    check_listen(listen)


# SRV 26: crash recovery


@pytest.mark.anyio
async def test_srv_26_api_tasks_a_crash_left_running_are_failed_and_audited_once(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        runtime = server.runtime
        clock = SystemClock()
        left = Task.new(UserId.local(), UserCommand(Channel.API), "left running", clock)
        chat = Task.new(UserId.local(), UserCommand(Channel.CLI), "open in a chat", clock)
        runtime.tasks.insert(left)
        runtime.tasks.insert(chat)
        recover_crashed_tasks(runtime)
        recover_crashed_tasks(runtime)
        after = runtime.tasks.get(UserId.local(), left.id)
        assert after is not None
        assert after.status == Failed("server stopped")
        other = runtime.tasks.get(UserId.local(), chat.id)
        assert other is not None
        assert other.status == Running()  # a chat open on the same machine is not the server's
        events = runtime.audit.for_task(left.id)
        assert [(e.kind, e.actor.kind, e.detail["reason"]) for e in events] == [
            ("task_finished", "system", "server stopped")
        ]


# SRV 21: the spend limit


@pytest.mark.anyio
async def test_srv_21_a_new_task_is_refused_at_the_limit_and_nothing_runs(tmp_path: Path) -> None:
    clock = SystemClock()
    meter = SpendMeter({}, Decimal("0.50"), clock, spent_today=Decimal("0.50"))
    async with serving(tmp_path, says("hi"), options={"spend": meter}) as server:
        token = server.pair_directly("laptop")
        refused = await server.request("POST", "/tasks", token, json={"text": "do it"})
        assert refused.status_code == 429
        assert refused.json() == {"error": "today's spend limit is reached"}
        assert server.runtime.tasks.recent(UserId.local(), 10) == []
        assert server.runtime.audit.without_task() == []


@pytest.mark.anyio
async def test_srv_21_under_the_limit_the_task_runs(tmp_path: Path) -> None:
    meter = SpendMeter({}, Decimal("0.50"), SystemClock(), spent_today=Decimal("0.49"))
    async with serving(tmp_path, says("hi"), options={"spend": meter}) as server:
        token = server.pair_directly("laptop")
        task_id = await server.send(token, "do it")
        assert (await server.ended(token, task_id))["status"] == "succeeded"


# SRV 20, 21: the chat's meter and the server's, seeded from the log


async def run_once(home: Path, limit: Decimal | None) -> tuple[object, list[object]]:
    prepare_home(home)
    config = parse_config(
        PRICED + '[prices]\n"openai:gpt-test" = { input = 1000.0, output = 1000.0 }\n'
    )
    runtime = await build_runtime(
        config,
        home=home,
        user_home=home,
        key=Secret(KEY),
        transport=FixtureTransport(reply=(FIXTURES / "openai" / "reply_text.json").read_text()),
        trash=lambda _path: None,
        spend_limit=limit,
    )
    try:
        before = runtime.meter.limit_reached if runtime.meter else None
        await runtime.run_task("hello", approver=ScriptedApprover())
        assert runtime.logs is not None
        calls = [r for r in runtime.logs.handler.recent(None, None, 100) if r.event == "model_call"]
        return before, [row.fields.get("cost") for row in calls]
    finally:
        runtime.close()


@pytest.mark.anyio
async def test_srv_20_the_chat_logs_what_a_call_cost_when_the_model_has_a_price(
    tmp_path: Path,
) -> None:
    _, costs = await run_once(tmp_path / "home", None)
    assert len(costs) == 1
    assert costs[0] is not None
    assert float(str(costs[0])) > 0


@pytest.mark.anyio
async def test_srv_21_a_restart_counts_what_was_already_spent_today(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _, costs = await run_once(home, None)
    spent = Decimal(str(costs[0]))
    reached, _ = await run_once(home, spent)  # a second start, with a limit of what is spent
    assert reached is True
    fresh, _ = await run_once(tmp_path / "other", spent)
    assert fresh is False


@pytest.mark.anyio
async def test_srv_21_only_what_was_spent_since_midnight_utc_counts_toward_the_limit(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    prepare_home(home)
    midnight = int(time.time() * 1000) // DAY_MS * DAY_MS
    handler = SqliteLogHandler(home / DATABASE_NAME, Redactor([]))
    for at, cost in ((midnight - 1, 5.0), (midnight, 0.6)):  # yesterday's last ms, today's first
        record = logging.LogRecord("t", logging.INFO, "", 0, "call", None, None)
        record.created = at / 1000
        record.__dict__.update(event="model_call", data={"cost": cost})
        handler.emit(record)
    handler.close()
    config = parse_config(PRICED)
    for limit, expected in ((Decimal("0.6"), True), (Decimal("0.7"), False)):
        runtime = await build_runtime(
            config,
            home=home,
            user_home=home,
            key=Secret(KEY),
            transport=FixtureTransport(reply="{}"),
            trash=lambda _path: None,
            spend_limit=limit,
        )
        try:
            assert runtime.meter is not None
            assert runtime.meter.limit_reached is expected
        finally:
            runtime.close()


# SRV 25: stopping


@pytest.mark.anyio
async def test_srv_25_stopping_cancels_each_running_task_and_records_why(tmp_path: Path) -> None:
    async with serving(tmp_path, HANG) as server:
        pending = PendingApprovals()
        tracker = TaskTracker(server.runtime, pending)
        reporter = RecordingReporter()
        run = asyncio.create_task(
            tracker.run_task(
                "work",
                approver=ScriptedApprover(),
                reporter=reporter,
                origin=UserCommand(Channel.API),
            )
        )
        while not reporter.events:
            await asyncio.sleep(0.01)
        tracker.stop()
        await tracker.wait(5)
        task, status = await run
        assert status == Cancelled()
        assert [
            e.detail for e in server.runtime.audit.for_task(task.id) if e.kind == "task_cancelled"
        ] == [{"reason": "server stopping"}]
        with pytest.raises(asyncio.CancelledError):
            await tracker.run_task(
                "late",
                approver=ScriptedApprover(),
                reporter=reporter,
                origin=UserCommand(Channel.API),
            )


# SRV 1, 24 to 27: the real process


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def test_srv_25_sigterm_stops_the_server_within_ten_seconds_and_cancels_the_running_task(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    (tmp_path / "work").mkdir()
    prepare_home(home)
    port = free_port()
    (home / "config.toml").write_text(
        f'model = "openai:gpt-test"\n[files]\nallowed = ["{tmp_path / "work"}"]\n'
        f'[server]\nport = {port}\n[prices]\n"openai:gpt-test" = {{ input = 1.0, output = 1.0 }}\n'
    )
    (home / "config.toml").chmod(0o600)
    devices = SqliteDeviceStore(home / "devices.db", SystemClock())
    code = devices.create_pairing_code("laptop", DeviceKind.DEVICE)
    devices.close()
    process = subprocess.Popen(
        [sys.executable, "-m", "tests.support.serve_process", str(home)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{base}/health", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        paired = httpx.post(f"{base}/pair", json={"code": code}, timeout=5)
        assert paired.status_code == 200
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}
        idle = httpx.get(f"{base}/tasks", headers=headers, timeout=5)
        assert idle.json() == {"tasks": []}  # SRV 1: nothing starts by itself
        sent = httpx.post(f"{base}/tasks", json={"text": "do it"}, headers=headers, timeout=5)
        assert sent.status_code == 202
        task_id = sent.json()["id"]
        stopped_at = time.monotonic()
        process.send_signal(signal.SIGTERM)
        _, err = process.communicate(timeout=10)
    finally:
        process.kill()
        process.wait()
    assert time.monotonic() - stopped_at < 10
    assert process.returncode == 0
    lines = [line for line in err.splitlines() if line.startswith("agentos serve")]
    assert len(lines) == 2  # SRV 27: one start line and one stop line, no content
    assert "do it" not in err
    assert lines[0].startswith("agentos serve ")
    assert f"127.0.0.1:{port}" in lines[0]
    assert "shell sandbox ok" in lines[0]
    assert lines[-1] == "agentos serve stopped"
    tasks = SqliteTaskStore(home / "agentos.db", Redactor([]))
    audit = SqliteAuditLog(home / "agentos.db", Redactor([]))
    try:
        task = tasks.get(UserId.local(), TaskId.parse(task_id))
        assert task is not None
        assert task.status == Cancelled()
        assert [e.detail for e in audit.for_task(task.id) if e.kind == "task_cancelled"] == [
            {"reason": "server stopping"}
        ]
    finally:
        tasks.close()
        audit.close()


# WEB 1: the real process serves the web interface


@contextlib.contextmanager
def serving_process(tmp_path: Path, model: str) -> Generator[tuple[str, str, int]]:
    """Starts `agentos serve` for real; yields the base address, a pairing code and the port."""
    home = tmp_path / "home"
    prepare_home(home)
    port = free_port()
    (home / "config.toml").write_text(f'model = "{model}"\n[server]\nport = {port}\n')
    (home / "config.toml").chmod(0o600)
    devices = SqliteDeviceStore(home / "devices.db", SystemClock())
    code = devices.create_pairing_code("browser", DeviceKind.DEVICE)
    devices.close()
    process = subprocess.Popen(
        [sys.executable, "-m", "tests.support.serve_process", str(home)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{base}/health", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        yield base, code, port
    finally:
        process.kill()
        process.wait()


def test_web_1_the_pairing_page_is_served_with_the_security_headers(tmp_path: Path) -> None:
    with serving_process(tmp_path, "openai:gpt-test") as (base, _, _):
        page = httpx.get(f"{base}/", timeout=5)
    assert page.status_code == 200
    assert 'action="/session"' in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/", "/health"])
def test_web_1_a_request_with_a_wrong_host_is_refused(tmp_path: Path, path: str) -> None:
    with serving_process(tmp_path, "openai:gpt-test") as (base, _, _):
        refused = httpx.get(f"{base}{path}", headers={"Host": "evil.example:80"}, timeout=5)
    assert refused.status_code == 421


def test_web_1_the_status_page_of_a_paired_browser_shows_the_configured_model(
    tmp_path: Path,
) -> None:
    with serving_process(tmp_path, "openai:gpt-status-check") as (base, code, port):
        origin = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, headers={"Origin": origin}, timeout=5) as browser:
            home = browser.get("/")
            token = re.search(r'name="form_token" value="([^"]+)"', home.text)
            assert token
            paired = browser.post("/session", data={"code": code, "form_token": token.group(1)})
            assert paired.status_code == 303
            status = browser.get("/status")
    assert status.status_code == 200
    assert "openai:gpt-status-check" in status.text


# GMCP 7: the daily sweep


def text_kept(db: Path) -> bool:
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT outcome FROM tasks").fetchone()[0] is not None


@pytest.mark.anyio
async def test_gmcp_7_serve_sweeps_once_a_day_while_running(tmp_path: Path) -> None:
    clock = FixedClock(Timestamp(1_766_000_000_000))
    store = SqliteTaskStore(tmp_path / "t.db", Redactor([]), clock)
    task = Task.new(UserId.local(), UserCommand(Channel.API), "read my mail", clock)
    store.insert(task)
    store.finish(task.finish(Succeeded("Dana wrote about the budget"), clock))
    store.mark_derived(task.id, DerivedSource.GOOGLE_GMAIL)
    sleep = FakeSleep(clock, limit=40)
    sweeper = asyncio.create_task(sweep_daily(store, clock, sleep))
    while len(sleep.requested) < 29:
        await asyncio.sleep(0)
    assert text_kept(tmp_path / "t.db")  # 29 days in, nothing is due yet
    while len(sleep.requested) < 40:
        await asyncio.sleep(0)
    sweeper.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sweeper
    assert sleep.requested == [24 * 60 * 60] * 40
    assert not text_kept(tmp_path / "t.db")  # deleted from the database, not just hidden
