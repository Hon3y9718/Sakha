"""`GET /metrics` and `GET /health`: numbers and fixed words about the server, never content."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.approval import ApprovalRequest
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject
from agentos.core.task import Sender
from agentos.core.time import Clock, Timestamp
from agentos.server.auth import Authenticator
from agentos.server.tasks import TaskReader
from agentos.store.logs import LogRow, ModelCalls

DAY_MS = 86_400_000
OUTCOMES = ("succeeded", "failed", "cancelled")


class TaskStats(TaskReader, Protocol):
    """The task store, with the counts and the write check metrics need."""

    def outcomes_since(self, since: Timestamp) -> dict[str, int]:
        """How many tasks ended since then, by outcome."""
        ...

    def running_count(self) -> int:
        """How many tasks have no outcome yet."""
        ...

    def writable(self) -> bool:
        """Whether the database takes writes."""
        ...


class LogStats(Protocol):
    """The log table's counts."""

    def spend_since(self, since: Timestamp) -> Decimal:
        """The dollars spent on model calls since then."""
        ...

    def model_calls_since(self, since: Timestamp) -> ModelCalls:
        """Model call totals since then."""
        ...

    def tokens_since(self, since: Timestamp) -> int:
        """The input and output tokens of every model call since then."""
        ...

    def unpriced_calls_since(self, since: Timestamp) -> int:
        """How many finished model calls since then have an unknown cost."""
        ...

    def errors_since(self, since: Timestamp) -> int:
        """How many error records since then."""
        ...

    def recent(
        self,
        task: TaskId | None,
        level: str | None,
        limit: int,
        *,
        offset: int = 0,
        since: Timestamp | None = None,
        until: Timestamp | None = None,
    ) -> list[LogRow]:
        """The newest rows after skipping `offset`, oldest first (what `agentos logs` reads)."""
        ...


class PendingList(Protocol):
    """The open approval requests."""

    def pending(self) -> tuple[ApprovalRequest, ...]:
        """The open requests."""
        ...


@dataclass(frozen=True, slots=True)
class Metrics:
    """The server's figures. Counts, money, times and one yes or no; no content."""

    running_tasks: int
    pending_approvals: int
    tasks_by_outcome: Mapping[str, int]  # over the last 24 hours
    errors: int  # over the last 24 hours
    model_calls: ModelCalls  # over the last 24 hours
    spend_today: Decimal  # the UTC day
    spend_month: Decimal  # the UTC month
    uptime_seconds: int
    sandbox_works: bool
    tokens_today: int = 0  # the UTC day, priced or not
    unpriced_today: int = 0  # model calls today whose cost is unknown
    unpriced_month: int = 0

    def as_json(self) -> JsonObject:
        """What `/metrics` sends."""
        calls = self.model_calls
        return {
            "running_tasks": self.running_tasks,
            "pending_approvals": self.pending_approvals,
            "tasks_24h": {name: self.tasks_by_outcome.get(name, 0) for name in OUTCOMES},
            "errors_24h": self.errors,
            "model_calls_24h": {
                "count": calls.count,
                "tokens_in": calls.tokens_in,
                "tokens_out": calls.tokens_out,
                "latency_ms_average": _average_latency(calls),
            },
            "spend_today": str(self.spend_today),
            "spend_month": str(self.spend_month),
            "uptime_seconds": self.uptime_seconds,
            "sandbox": _state(self.sandbox_works),
        }


def spend_text(amount: Decimal, unpriced: int) -> str:
    """Dollars as shown, or "cost unknown" for what had no price: never $0 for an unpriced call."""
    if not unpriced:
        return f"${amount:.2f}"
    if not amount:
        return "cost unknown"
    return f"${amount:.2f} (some calls unpriced)"


def _average_latency(calls: ModelCalls) -> int:
    return calls.latency_ms // calls.count if calls.count else 0


def _state(works: bool) -> str:
    return "ok" if works else "unavailable"


def monitor_lines(metrics: Metrics) -> list[str]:
    """The plain lines `agentos monitor` prints."""
    calls = metrics.model_calls
    days, rest = divmod(metrics.uptime_seconds, DAY_MS // 1000)
    outcomes = ", ".join(f"{metrics.tasks_by_outcome.get(name, 0)} {name}" for name in OUTCOMES)
    model_line = f"model calls in 24h: {calls.count}"
    if calls.count:
        model_line += (
            f" ({calls.tokens_in} tokens in, {calls.tokens_out} out, "
            f"{_average_latency(calls)} ms on average)"
        )
    return [
        f"uptime: {days}d {rest // 3600}h {rest % 3600 // 60}m",
        f"shell sandbox: {_state(metrics.sandbox_works)}",
        f"running tasks: {metrics.running_tasks}",
        f"pending approvals: {metrics.pending_approvals}",
        f"tasks in 24h: {outcomes}",
        f"errors in 24h: {metrics.errors}",
        model_line,
        f"spend: {spend_text(metrics.spend_today, metrics.unpriced_today)} today, "
        f"{spend_text(metrics.spend_month, metrics.unpriced_month)} this month",
    ]


class Observer:
    """Reads the server's figures from the stores; the web status page reads the same ones."""

    def __init__(
        self,
        tasks: TaskStats,
        logs: LogStats | None,
        pending: PendingList | None,
        clock: Clock,
        sandbox_works: bool,
    ) -> None:
        self._tasks = tasks
        self._logs = logs
        self._pending = pending
        self._clock = clock
        self._sandbox_works = sandbox_works
        self._started = clock.now()

    def collect(self) -> Metrics:
        """Reads the figures from the stores now."""
        now = self._clock.now()
        window = Timestamp(now.millis - DAY_MS)
        moment = datetime.fromtimestamp(now.millis / 1000, UTC)
        day = Timestamp(now.millis - now.millis % DAY_MS)
        month = Timestamp(int(moment.replace(day=1, hour=0, minute=0, second=0).timestamp()) * 1000)
        logs = self._logs
        return Metrics(
            running_tasks=self._tasks.running_count(),
            pending_approvals=len(self._pending.pending()) if self._pending else 0,
            tasks_by_outcome=self._tasks.outcomes_since(window),
            errors=logs.errors_since(window) if logs else 0,
            model_calls=logs.model_calls_since(window) if logs else ModelCalls(0, 0, 0, 0),
            spend_today=logs.spend_since(day) if logs else Decimal(0),
            spend_month=logs.spend_since(month) if logs else Decimal(0),
            uptime_seconds=(now.millis - self._started.millis) // 1000,
            sandbox_works=self._sandbox_works,
            tokens_today=logs.tokens_since(day) if logs else 0,
            unpriced_today=logs.unpriced_calls_since(day) if logs else 0,
            unpriced_month=logs.unpriced_calls_since(month) if logs else 0,
        )

    async def metrics(self, _request: Request, sender: Sender) -> Response:
        if sender.kind is not DeviceKind.DEVICE:
            return JSONResponse({"error": "only a device may read the metrics"}, status_code=403)
        return JSONResponse(self.collect().as_json())

    async def health(self, _request: Request, _sender: Sender) -> Response:
        database = self._tasks.writable()
        return JSONResponse(
            {
                "ready": database and self._sandbox_works,
                "database": "ok" if database else "failed",
                "sandbox": _state(self._sandbox_works),
            }
        )


def metrics_routes(auth: Authenticator, observer: Observer) -> list[Route]:
    """`/metrics` (devices only) and `/health` (any paired token)."""
    return [
        Route("/metrics", auth.required(observer.metrics), methods=["GET"]),
        Route("/health", auth.required(observer.health), methods=["GET"]),
    ]
