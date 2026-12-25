"""Runs the user's standing orders while the chat is open.

It wakes when the next order is due, asks `core.scheduler.due` what to do, and starts each due
order as a task of its own through the runtime: the same agent, gate and approver as a typed
command, and no conversation history. Every run, skipped time and automatic pause is audited, and
nothing here can approve anything or change an order but pause it after repeated failures.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from zoneinfo import ZoneInfo

from agentos.cli.runtime import Runtime
from agentos.core.approval import Approver
from agentos.core.audit import Actor, AuditError, AuditEvent
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject
from agentos.core.orders import OrderStore, OrderStoreError, RunOutcome, StandingOrder
from agentos.core.schedule import next_run, parse_schedule
from agentos.core.scheduler import (
    FAILURES_BEFORE_PAUSE,
    Limits,
    SkipReason,
    Start,
    due,
)
from agentos.core.task import Cancelled, FromOrder, Succeeded, Task, TaskError, TaskStoreError
from agentos.core.time import Timestamp

type Sleep = Callable[[float], Awaitable[None]]
type Say = Callable[[str], Awaitable[None]]

MAX_NAP_SECS = 60.0  # so an order added or resumed meanwhile, or a changed clock, is noticed
_DAY_MS = 24 * 60 * 60 * 1000
_SYSTEM = Actor("system", "scheduler")


class OrderScheduler:
    """Starts due orders, one task each, and keeps track of the runs in progress."""

    def __init__(
        self,
        runtime: Runtime,
        store: OrderStore,
        approver: Approver,
        say: Say,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._runtime = runtime
        self._store = store
        self._approver = approver
        self._say_line = say
        self._sleep = sleep
        self._runs: dict[uuid.UUID, tuple[Timestamp, asyncio.Task[None]]] = {}  # with its time
        self._loop: asyncio.Task[None] | None = None
        self._closed = False
        self._budget_told = False
        self._last_trouble: str | None = None
        self._troubled = False  # whether this round had a record that could not be written

    @property
    def running(self) -> frozenset[uuid.UUID]:
        """The ids of the orders whose runs are still going."""
        return frozenset(self._runs)

    def start(self) -> None:
        """Begins waking for due orders, unless the config turns orders off."""
        if self._runtime.orders.enabled and self._loop is None:
            self._loop = asyncio.create_task(self._wake_loop())

    async def close(self) -> None:
        """Stops waking and cancels every run in progress. Nothing starts afterwards."""
        self._closed = True
        if self._loop is not None:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)
        await self.cancel_all()

    async def cancel_all(self) -> None:
        """Cancels every run in progress at once; each is recorded as cancelled."""
        runs = [run for _, run in self._runs.values()]
        for run in runs:
            run.cancel()
        await asyncio.gather(*runs, return_exceptions=True)

    async def tick(self) -> None:
        """Starts what is due now and records what was skipped."""
        if self._closed or not self._runtime.orders.enabled:
            return
        self._troubled = False
        try:
            await self._decide()
        except (OrderStoreError, AuditError) as error:
            await self._trouble(error)
        if not self._troubled:
            self._last_trouble = None

    async def _wake_loop(self) -> None:
        while True:
            await self.tick()
            await self._sleep(self._nap())

    def _nap(self) -> float:
        now = self._runtime.clock.now()
        nap = MAX_NAP_SECS
        try:
            orders = self._store.list(self._runtime.user)
        except OrderStoreError:
            return nap
        for order in orders:
            if not order.enabled:
                continue
            schedule = parse_schedule(order.schedule, min_interval_minutes=1)
            moment = next_run(schedule, now, ZoneInfo(order.zone), order.created_at)
            if moment is not None:
                nap = min(nap, (moment.millis - now.millis) / 1000)
        return nap

    async def _decide(self) -> None:
        runtime, config = self._runtime, self._runtime.orders
        now = runtime.clock.now()
        orders = self._store.list(runtime.user)
        states = {order.id: self._store.state(order.id) for order in orders}
        used = self._store.tokens_since(runtime.user, Timestamp(now.millis - _DAY_MS))
        decision = due(
            orders,
            states,
            now,
            self._runs.keys(),
            Limits(config.catch_up_minutes, config.max_parallel, config.daily_token_budget),
            zones=ZoneInfo,
            token_runs=[(now, used)],
        )
        for order in decision.to_pause:
            await self._guarded(self._pause(order, now))
        for skip in decision.skipped:
            going = self._runs.get(skip.order.id)
            if going is not None and going[0] == skip.scheduled:
                continue  # the run going now is for this time; it records its own outcome
            await self._guarded(self._skip(skip.order, skip.scheduled, skip.reason, now))
        if decision.start:
            self._budget_told = False
        for start in decision.start:
            run = asyncio.Task(self._run(start), loop=asyncio.get_running_loop(), eager_start=True)
            if not run.done():  # a run that ended while starting has nothing to track
                self._runs[start.order.id] = (start.scheduled, run)

    async def _guarded(self, step: Awaitable[None]) -> None:
        """One order's record failing must not stop the others."""
        try:
            await step
        except (OrderStoreError, AuditError) as error:
            await self._trouble(error)

    async def _skip(
        self, order: StandingOrder, scheduled: Timestamp, reason: SkipReason, now: Timestamp
    ) -> None:
        detail: JsonObject = {
            "order": str(order.id),
            "scheduled": scheduled.millis,
            "reason": reason.value,
        }
        self._audit("order_run_skipped", detail, now)
        outcome = RunOutcome.MISSED if reason is SkipReason.MISSED else RunOutcome.SKIPPED
        self._store.record_run(order.id, scheduled, outcome, 0, now)
        if reason is SkipReason.BUDGET and not self._budget_told:
            self._budget_told = True
            await self._say(
                "orders: the daily token budget is used up, so no order runs until it frees up"
            )

    async def _pause(self, order: StandingOrder, now: Timestamp) -> None:
        reason = f"{FAILURES_BEFORE_PAUSE} failed runs in a row"
        detail: JsonObject = {"order": str(order.id), "name": order.name, "reason": reason}
        self._audit("order_paused", detail, now)
        self._store.set_enabled(order.user, order.name, False)
        label = escape_for_display(order.name)
        await self._say(f"order {label}: paused after {reason}. Resume it with /orders resume.")

    def _audit(self, kind: str, detail: JsonObject, now: Timestamp) -> None:
        self._runtime.audit.append(
            AuditEvent(uuid.uuid7(), now, self._runtime.user, None, _SYSTEM, kind, "ok", detail)
        )

    async def _run(self, start: Start) -> None:
        order, runtime = start.order, self._runtime
        label = escape_for_display(order.name)
        tokens = 0
        try:
            await self._say(f"order {label}: started")
            task, status = await runtime.run_task(
                order.text,
                approver=self._approver,
                origin=FromOrder(order.id, order.name),
                approval_timeout_secs=runtime.orders.approval_wait_minutes * 60,
            )
        except (TaskError, TaskStoreError) as error:
            outcome, ending = RunOutcome.FAILED, f"failed: {escape_for_display(str(error))}"
        except asyncio.CancelledError:
            outcome, ending = RunOutcome.CANCELLED, "cancelled"
        else:
            tokens = self._tokens(task)
            match status:
                case Succeeded():
                    outcome = RunOutcome.SUCCEEDED
                case Cancelled():
                    outcome = RunOutcome.CANCELLED
                case _:
                    outcome = RunOutcome.FAILED
            ending = f"{outcome.value}, task {task.id}"
        finally:
            self._runs.pop(order.id, None)
        try:
            # A later time may have been skipped while this ran; the order must not go back.
            last = self._store.state(order.id).last_scheduled
            scheduled = max(start.scheduled, last) if last is not None else start.scheduled
            self._store.record_run(order.id, scheduled, outcome, tokens, runtime.clock.now())
        except OrderStoreError as error:
            await self._trouble(error)
        await self._say(f"order {label}: {ending}")

    def _tokens(self, task: Task) -> int:
        try:
            events = self._runtime.audit.for_task(task.id)
        except AuditError:
            return 0
        used = 0
        for event in events:
            if event.kind == "model_call":
                for key in ("tokens_in", "tokens_out"):
                    count = event.detail.get(key)
                    used += count if isinstance(count, int) else 0
        return used

    async def _trouble(self, error: Exception) -> None:
        """Tells the user once that a record could not be written."""
        self._troubled = True
        message = f"orders: {escape_for_display(str(error))}"
        if message != self._last_trouble:
            self._last_trouble = message
            await self._say(message)

    async def _say(self, text: str) -> None:
        if not self._closed:
            await self._say_line(text)
