"""Acceptance tests for standing orders on the server (docs/PLAN.md, SSC 1 to 7)."""

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from pathlib import Path

import httpx

from agentos.cli.home import prepare_home
from agentos.core.devices import DeviceKind
from agentos.core.ids import UserId
from agentos.core.orders import RunOutcome, StandingOrder
from agentos.core.secrets import Redactor
from agentos.core.task import FromOrder, Running, Task
from agentos.core.time import SystemClock, Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from agentos.store.orders import SqliteOrderStore
from agentos.store.tasks import SqliteTaskStore
from tests.cli.test_serve import free_port
from tests.support.clock import FixedClock

ROOT = Path(__file__).resolve().parents[2]
USER = UserId.local()
MINUTE = 60_000
ORDER_TEXT = "tidy the old file"


@dataclass
class ServerRun:
    base: str
    headers: dict[str, str]
    home: Path
    file: Path
    process: subprocess.Popen[str]

    def tasks(self) -> list[Task]:
        store = SqliteTaskStore(self.home / "agentos.db", Redactor([]))
        try:
            return list(store.recent(USER, 50))
        finally:
            store.close()

    def audit_kinds(self) -> list[str]:
        log = SqliteAuditLog(self.home / "agentos.db", Redactor([]))
        try:
            return [e.kind for task in self.tasks() for e in log.for_task(task.id)]
        finally:
            log.close()

    def last_outcome(self) -> RunOutcome | None:
        store = SqliteOrderStore(self.home / "agentos.db", Redactor([]))
        try:
            return store.state(store.list(USER)[0].id).last_outcome
        finally:
            store.close()


def wait_for(check: Callable[[], bool], seconds: float = 15) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("it never happened")


@contextlib.contextmanager
def serving_orders(
    tmp_path: Path, mode: str, *, enabled: bool = True, with_order: bool = True
) -> Generator[ServerRun]:
    """Starts `agentos serve` for real with one order that is due now (it missed its time)."""
    home = tmp_path / "home"
    work = tmp_path / "work"
    work.mkdir()
    old = work / "old.txt"
    old.write_text("x")
    prepare_home(home)
    port = free_port()
    (home / "config.toml").write_text(
        f'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n[server]\nport = {port}\n'
        f"[orders]\nenabled = {str(enabled).lower()}\n"
        '[prices]\n"openai:gpt-test" = { input = 1.0, output = 1.0 }\n'
    )
    (home / "config.toml").chmod(0o600)
    created = Timestamp(SystemClock().now().millis - 20 * MINUTE)
    if with_order:
        orders = SqliteOrderStore(home / "agentos.db", Redactor([]))
        orders.add(
            StandingOrder.new(
                USER, "tidy", ORDER_TEXT, "every 15 minutes", "UTC", FixedClock(created)
            )
        )
        orders.close()
    devices = SqliteDeviceStore(home / "devices.db", SystemClock())
    code = devices.create_pairing_code("laptop", DeviceKind.DEVICE)
    devices.close()
    process = subprocess.Popen(
        [sys.executable, "-m", "tests.support.serve_orders_process", str(home), mode, str(old)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stderr=subprocess.DEVNULL,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        wait_for(lambda: _up(base))
        token = httpx.post(f"{base}/pair", json={"code": code}, timeout=5).json()["token"]
        yield ServerRun(base, {"Authorization": f"Bearer {token}"}, home, old, process)
    finally:
        process.kill()
        process.wait()


def _up(base: str) -> bool:
    try:
        httpx.get(f"{base}/health", timeout=1)
    except httpx.TransportError:
        return False
    return True


def test_ssc_1_2_3_5_a_due_order_runs_once_and_its_delete_waits_for_the_paired_device(
    tmp_path: Path,
) -> None:
    with serving_orders(tmp_path, "delete") as server:

        def asked() -> list[dict[str, str]]:
            found = httpx.get(f"{server.base}/approvals", headers=server.headers, timeout=5)
            return found.json()["approvals"]

        wait_for(lambda: bool(asked()))
        question = asked()[0]
        assert question["agent"] == "order tidy"
        time.sleep(0.5)
        assert server.file.exists()  # waiting is never approving
        answer = {"answer": "approve", "channel": "desktop"}
        url = f"{server.base}/approvals/{question['id']}"
        assert httpx.post(url, json=answer, headers=server.headers, timeout=5).status_code == 200
        wait_for(lambda: not server.file.exists())
        wait_for(lambda: server.last_outcome() is RunOutcome.SUCCEEDED)
        tasks = server.tasks()
        assert len(tasks) == 1
        origin = tasks[0].origin
        assert isinstance(origin, FromOrder)
        assert origin.name == "tidy"
        kinds = server.audit_kinds()
        assert kinds.count("task_started") == 1
        assert "approval_requested" in kinds
        assert "approval_answered" in kinds


def test_ssc_4_stopping_the_server_cancels_the_order_run_in_progress(tmp_path: Path) -> None:
    with serving_orders(tmp_path, "hang") as server:
        wait_for(lambda: any(t.status == Running() for t in server.tasks()))
        stopped_at = time.monotonic()
        server.process.send_signal(signal.SIGTERM)
        assert server.process.wait(timeout=10) == 0
        assert time.monotonic() - stopped_at < 10
        assert server.last_outcome() is RunOutcome.CANCELLED


def test_ssc_6_a_failed_order_run_is_recorded_and_the_server_keeps_answering(
    tmp_path: Path,
) -> None:
    with serving_orders(tmp_path, "fail") as server:
        wait_for(lambda: server.last_outcome() is RunOutcome.FAILED)
        assert (
            httpx.get(f"{server.base}/tasks", headers=server.headers, timeout=5).status_code == 200
        )
        assert server.process.poll() is None


def test_ssc_7_with_orders_turned_off_nothing_runs(tmp_path: Path) -> None:
    with serving_orders(tmp_path, "delete", enabled=False) as server:
        time.sleep(1.5)
        assert server.tasks() == []
        assert server.file.exists()


def test_ssc_1_a_server_with_no_orders_starts_no_task(tmp_path: Path) -> None:
    with serving_orders(tmp_path, "delete", with_order=False) as server:
        time.sleep(1.5)
        assert server.tasks() == []
