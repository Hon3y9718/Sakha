"""Acceptance tests for /metrics and /health (docs/PLAN.md, SRV 22, 23 and 28)."""

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from starlette.applications import Starlette

from agentos.core.approval import ApprovalRequest
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.pending import PendingApprovals
from agentos.core.time import Timestamp
from agentos.server.app import create_app
from agentos.server.metrics import Metrics, monitor_lines
from agentos.store.logs import ModelCalls
from tests.server.harness import Server, serving
from tests.support.approval import ScriptedApprover
from tests.support.model import says

pytestmark = pytest.mark.anyio

HOUR = 3_600_000
DAY = 24 * HOUR
MARKER = "zx-marker-7431"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def build(
    server: Server,
    *,
    pending: PendingApprovals | None = None,
    sandbox_works: bool = True,
    bare: bool = False,
) -> Starlette:
    runtime = server.runtime
    return create_app(
        devices=server.devices,
        runner=runtime,
        tasks=runtime.tasks,
        audit=runtime.audit,
        user=runtime.user,
        redactor=runtime.redactor,
        approver=ScriptedApprover(),
        clock=server.clock,
        limiter=server.limiter,
        max_running_tasks=2,
        logs=None if bare or not runtime.logs else runtime.logs.handler,
        pending=None if bare else pending or PendingApprovals(),
        sandbox_works=sandbox_works,
    )


async def call(app: Starlette, path: str, token: str | None, method: str = "GET") -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = httpx.ASGITransport(app=app, client=("10.0.0.5", 4000))
    async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
        return await client.request(method, path, headers=headers)


async def run_task(app: Starlette, server: Server, token: str, text: str) -> None:
    transport = httpx.ASGITransport(app=app, client=("10.0.0.5", 4000))
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
        sent = await client.post("/tasks", headers=headers, json={"text": text})
        assert sent.status_code == 202
        for _ in range(500):
            body = (await client.get(f"/tasks/{sent.json()['id']}", headers=headers)).json()
            if body["status"] != "running":
                return
            await asyncio.sleep(0.01)
    raise AssertionError("the task never ended")


def put_log(server: Server, at: int, level: int, event: str, **data: object) -> None:
    """Writes a log row stamped at a chosen time."""
    record = logging.LogRecord("agentos.test", level, __file__, 1, event, None, None)
    record.created = at / 1000
    record.event = event
    record.data = data
    assert server.runtime.logs is not None
    server.runtime.logs.handler.emit(record)


def utc_ms(year: int, month: int, day: int, hour: int = 0) -> int:
    return int(datetime(year, month, day, hour, tzinfo=UTC).timestamp() * 1000)


# SRV 22


async def test_srv_22_metrics_count_what_the_server_did(tmp_path: Path) -> None:
    async with serving(tmp_path, says("done")) as server:
        app = build(server)
        token = server.pair_directly("laptop")
        await run_task(app, server, token, "do it")
        body = (await call(app, "/metrics", token)).json()
        assert body["running_tasks"] == 0
        assert body["pending_approvals"] == 0
        assert body["tasks_24h"] == {"succeeded": 1, "failed": 0, "cancelled": 0}
        assert body["model_calls_24h"] == {
            "count": 1,
            "tokens_in": 10,
            "tokens_out": 5,
            "latency_ms_average": body["model_calls_24h"]["latency_ms_average"],
        }
        assert isinstance(body["model_calls_24h"]["latency_ms_average"], int)
        assert body["errors_24h"] == 0
        assert body["sandbox"] == "ok"


async def test_srv_22_metrics_show_open_approvals_and_the_sandbox_state(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        pending = PendingApprovals()
        request = ApprovalRequest(
            uuid.uuid4(), TaskId.new(), server.runtime.user, "shell", "run x", "needs asking"
        )
        waiting = asyncio.create_task(pending.request(request))
        await asyncio.sleep(0)
        app = build(server, pending=pending, sandbox_works=False)
        body = (await call(app, "/metrics", server.pair_directly("laptop"))).json()
        assert (body["pending_approvals"], body["sandbox"]) == (1, "unavailable")
        pending.cancel_all()
        await waiting


async def test_srv_22_only_the_last_24_hours_count_and_spend_follows_the_utc_day_and_month(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        now = server.clock.now().millis
        today, month_start = utc_ms(2025, 12, 17), utc_ms(2025, 12, 1)
        assert today <= now - HOUR  # the fixed time is late enough in its day for these rows
        put_log(server, now - 23 * HOUR, logging.ERROR, "e1")
        put_log(server, now - 25 * HOUR, logging.ERROR, "e2")
        put_log(server, today + 1, logging.INFO, "model_call", cost=1.0)
        put_log(server, today - 1, logging.INFO, "model_call", cost=2.0)
        put_log(server, month_start, logging.INFO, "model_call", cost=4.0)
        put_log(server, month_start - 1, logging.INFO, "model_call", cost=8.0)
        body = (await call(build(server), "/metrics", server.pair_directly("laptop"))).json()
        assert body["errors_24h"] == 1
        assert (Decimal(body["spend_today"]), Decimal(body["spend_month"])) == (
            Decimal(1),
            Decimal(7),
        )
        assert body["model_calls_24h"]["count"] == 2  # the first and the second model_call rows


async def test_srv_22_finished_tasks_older_than_24_hours_drop_out(tmp_path: Path) -> None:
    async with serving(tmp_path, says("done")) as server:
        app = build(server)
        token = server.pair_directly("laptop")
        await run_task(app, server, token, "do it")
        server.clock.set(Timestamp(int(time.time() * 1000) + DAY + 60_000))
        body = (await call(app, "/metrics", token)).json()
        assert body["tasks_24h"] == {"succeeded": 0, "failed": 0, "cancelled": 0}


async def test_srv_22_uptime_counts_from_the_start_on_the_injected_clock(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        app = build(server)
        server.clock.advance(3_600_500)
        body = (await call(app, "/metrics", server.pair_directly("laptop"))).json()
        assert body["uptime_seconds"] == 3600


async def test_srv_22_without_logs_or_approvals_wired_in_the_figures_are_zero(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        put_log(server, server.clock.now().millis, logging.ERROR, "oops", cost=1.0)
        body = (await call(build(server, bare=True), "/metrics", server.pair_directly("a"))).json()
        assert (body["errors_24h"], body["pending_approvals"]) == (0, 0)
        assert body["model_calls_24h"] == {
            "count": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms_average": 0,
        }
        assert (body["spend_today"], body["spend_month"]) == ("0", "0")


async def test_srv_22_metrics_are_for_devices_only(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        app = build(server)
        client = server.pair_directly("bot", DeviceKind.CLIENT)
        assert (await call(app, "/metrics", client)).status_code == 403
        assert (await call(app, "/metrics", None)).status_code == 401
        assert (await call(app, "/metrics", "wrong")).status_code == 401


async def test_srv_22_no_task_or_model_text_ever_reaches_metrics(tmp_path: Path) -> None:
    async with serving(tmp_path, says(f"reply {MARKER}")) as server:
        app = build(server)
        token = server.pair_directly("laptop")
        await run_task(app, server, token, f"please {MARKER}")
        put_log(server, server.clock.now().millis, logging.ERROR, "oops", note=MARKER)
        metrics = await call(app, "/metrics", token)
        assert metrics.json()["errors_24h"] == 1
        assert MARKER not in metrics.text
        assert MARKER not in (await call(app, "/health", token)).text


# SRV 23, 28


async def test_srv_23_health_says_whether_the_server_can_take_tasks_and_nothing_else(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        device = server.pair_directly("laptop")
        client = server.pair_directly("bot", DeviceKind.CLIENT)
        app = build(server)
        for token in (device, client):
            response = await call(app, "/health", token)
            assert response.status_code == 200
            assert response.json() == {"ready": True, "database": "ok", "sandbox": "ok"}


async def test_srv_28_health_is_not_ready_when_the_sandbox_does_not_work(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        app = build(server, sandbox_works=False)
        body = (await call(app, "/health", server.pair_directly("laptop"))).json()
        assert body == {"ready": False, "database": "ok", "sandbox": "unavailable"}


async def test_srv_23_health_is_not_ready_when_the_database_cannot_be_written(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as server:
        token = server.pair_directly("laptop")
        app = build(server)
        server.runtime.tasks.close()
        body = (await call(app, "/health", token)).json()
        assert body == {"ready": False, "database": "failed", "sandbox": "ok"}


async def test_srv_23_health_needs_a_token(tmp_path: Path) -> None:
    async with serving(tmp_path) as server:
        app = build(server)
        assert (await call(app, "/health", None)).status_code == 401
        assert (await call(app, "/health", "wrong")).status_code == 401


def test_srv_23_the_monitor_lines_show_every_figure_in_plain_text() -> None:
    metrics = Metrics(
        running_tasks=2,
        pending_approvals=1,
        tasks_by_outcome={"succeeded": 5, "failed": 1, "cancelled": 0},
        errors=3,
        model_calls=ModelCalls(count=4, tokens_in=400, tokens_out=80, latency_ms=2000),
        spend_today=Decimal("1.50"),
        spend_month=Decimal("12.25"),
        uptime_seconds=93_784,
        sandbox_works=False,
    )
    assert monitor_lines(metrics) == [
        "uptime: 1d 2h 3m",
        "shell sandbox: unavailable",
        "running tasks: 2",
        "pending approvals: 1",
        "tasks in 24h: 5 succeeded, 1 failed, 0 cancelled",
        "errors in 24h: 3",
        "model calls in 24h: 4 (400 tokens in, 80 out, 500 ms on average)",
        "spend: $1.50 today, $12.25 this month",
    ]


def test_srv_23_the_monitor_lines_cope_with_no_model_calls() -> None:
    metrics = Metrics(0, 0, {}, 0, ModelCalls(0, 0, 0, 0), Decimal(0), Decimal(0), 5, True)
    lines = monitor_lines(metrics)
    assert "model calls in 24h: 0" in lines
    assert "uptime: 0d 0h 0m" in lines
    assert "tasks in 24h: 0 succeeded, 0 failed, 0 cancelled" in lines
    assert "shell sandbox: ok" in lines


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [(3600, "0d 1h 0m"), (7140, "0d 1h 59m"), (86_400, "1d 0h 0m")],
)
def test_srv_23_the_monitor_shows_uptime_in_days_hours_and_minutes(
    seconds: int, shown: str
) -> None:
    metrics = Metrics(0, 0, {}, 0, ModelCalls(0, 0, 0, 0), Decimal(0), Decimal(0), seconds, True)
    assert f"uptime: {shown}" in monitor_lines(metrics)
