"""Acceptance tests for running standing orders in the chat (docs/PLAN.md, SCHED 20 to 23)."""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from agentos.cli.app import ChatApp
from agentos.cli.home import prepare_home
from agentos.cli.runtime import Runtime, build_runtime
from agentos.cli.scheduler import OrderScheduler
from agentos.core.approval import Approver
from agentos.core.config import parse_config
from agentos.core.ids import UserId
from agentos.core.orders import RunOutcome, StandingOrder
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled, Channel, FromOrder, Succeeded, UserCommand
from agentos.core.time import Timestamp
from agentos.store.orders import SqliteOrderStore
from agentos.store.tasks import SqliteTaskStore
from tests.support.approval import HangingApprover, ScriptedApprover
from tests.support.chat import Chat, drive, until
from tests.support.clock import FakeSleep, FixedClock
from tests.support.replies import Held, InOrder, text_reply, tool_call_reply
from tests.support.terminal import configured
from tests.support.transport import FixtureTransport

KEY = "sk-test-0123456789abcdef0123456789"
USER = UserId.local()
MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR
CHAT_CONFIG = 'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> Timestamp:
    moment = datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)
    return Timestamp(int(moment.timestamp()) * 1000)


CREATED = at(23, 12)
NINE = at(24, 9)


@dataclass
class Rig:
    runtime: Runtime
    store: SqliteOrderStore
    clock: FixedClock
    said: list[str]
    transport: FixtureTransport
    scheduler: OrderScheduler
    sleep: FakeSleep
    work: Path

    def add(
        self,
        name: str = "morning",
        schedule: str = "every day at 09:00",
        text: str = "read my mail",
        created: Timestamp = CREATED,
    ) -> StandingOrder:
        order = StandingOrder.new(USER, name, text, schedule, "UTC", FixedClock(created))
        self.store.add(order)
        return order

    async def idle(self) -> None:
        async with asyncio.timeout(10):
            while self.scheduler.running:
                await asyncio.sleep(0.01)

    def kinds(self) -> list[str]:
        return [e.kind for e in self.runtime.audit.without_task()]

    def events(self, kind: str) -> list[Any]:
        return [e for e in self.runtime.audit.without_task() if e.kind == kind]


@asynccontextmanager
async def rig(
    tmp_path: Path,
    *,
    orders: str = "",
    transport: FixtureTransport | None = None,
    now: Timestamp = NINE,
    approver: Approver | None = None,
    sleeps: int | None = None,
) -> AsyncGenerator[Rig]:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    config = parse_config(
        f'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'
        f"[shell]\nenabled = false\n[orders]\n{orders}\n"
    )
    prepare_home(tmp_path / "home")
    used = transport or FixtureTransport(reply=text_reply("done"))
    runtime = await build_runtime(
        config,
        home=tmp_path / "home",
        user_home=tmp_path,
        key=Secret(KEY),
        transport=used,
        trash=lambda _path: None,
    )
    clock = FixedClock(now)
    runtime.clock = clock
    store = SqliteOrderStore(tmp_path / "home" / "agentos.db", runtime.redactor)
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    sleep = FakeSleep(clock, sleeps)
    scheduler = OrderScheduler(runtime, store, approver or ScriptedApprover(), say, sleep)
    try:
        yield Rig(runtime, store, clock, said, used, scheduler, sleep, work)
    finally:
        await scheduler.close()
        store.close()
        runtime.close()


def run(scenario: Callable[[Path], Any], tmp_path: Path) -> None:
    asyncio.run(asyncio.wait_for(scenario(tmp_path), 60))


# SCHED 20: starting due orders


def test_sched_20_a_due_order_runs_as_an_order_task_with_no_history_and_is_recorded(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30)) as r:
            order = r.add()
            await r.scheduler.tick()
            await r.idle()
            task = r.runtime.tasks.recent(USER, 5)[0]
            assert task.origin == FromOrder(order.id, "morning")
            assert task.input == "read my mail"
            assert task.status == Succeeded("done")
            messages = r.transport.sent[0].body["messages"]
            assert isinstance(messages, list)
            assert [m["role"] for m in messages] == ["system", "user"]  # type: ignore[index]
            state = r.store.state(order.id)
            assert (state.last_outcome, state.last_scheduled) == (RunOutcome.SUCCEEDED, NINE)
            assert r.store.tokens_since(USER, Timestamp(0)) == 2
            assert len(r.said) == 2
            assert "morning" in r.said[0]
            assert "morning" in r.said[1]
            assert "succeeded" in r.said[1]
            assert str(task.id) in r.said[1]

    run(scenario, tmp_path)


def test_sched_20_nothing_starts_before_the_scheduled_time(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 8, 59)) as r:
            r.add()
            await r.scheduler.tick()
            assert r.runtime.tasks.recent(USER, 5) == []
            assert r.said == []
            assert r.transport.sent == []

    run(scenario, tmp_path)


def test_sched_20_the_order_name_is_escaped_in_the_lines_the_chat_shows(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30)) as r:
            odd = StandingOrder.new(
                USER, "ok", "read my mail", "every day at 09:00", "UTC", FixedClock(CREATED)
            )
            r.store.add(odd)
            sneaky = StandingOrder(
                UUID(int=7), USER, "a\x1b[31mb\u202eX", "text", "every day at 09:00", "UTC", True,
                CREATED,
            )  # fmt: skip
            r.store.add(sneaky)
            await r.scheduler.tick()
            await r.idle()
            shown = "\n".join(r.said)
            assert "\x1b" not in shown
            assert "\u202e" not in shown
            assert "a" in shown

    run(scenario, tmp_path)


def test_sched_20_the_scheduler_sleeps_until_the_next_due_time_then_starts_the_order(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 8, 59, 30), sleeps=1) as r:
            order = r.add()
            r.scheduler.start()
            async with asyncio.timeout(10):
                while r.store.state(order.id).last_outcome is None:
                    await asyncio.sleep(0.01)
            assert r.sleep.requested == [30.0]
            assert r.store.state(order.id).last_outcome is RunOutcome.SUCCEEDED

    run(scenario, tmp_path)


def test_sched_20_the_scheduler_never_sleeps_long_so_new_orders_are_noticed(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 3), sleeps=2) as r:
            r.add()
            r.scheduler.start()
            async with asyncio.timeout(10):
                while len(r.sleep.requested) < 2:
                    await asyncio.sleep(0.01)
            assert r.sleep.requested == [60.0, 60.0]

    run(scenario, tmp_path)


def test_sched_20_a_disabled_orders_section_starts_nothing(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, orders="enabled = false", now=at(24, 9, 0, 30), sleeps=3) as r:
            order = r.add()
            r.scheduler.start()
            await asyncio.sleep(0.05)
            await r.scheduler.tick()
            assert r.runtime.tasks.recent(USER, 5) == []
            assert r.store.state(order.id).last_scheduled is None
            assert r.sleep.requested == []
            assert r.transport.sent == []

    run(scenario, tmp_path)


def test_sched_20_an_order_run_waits_for_approval_as_long_as_the_config_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float | None] = []
    real = asyncio.timeout

    def spy(delay: float | None) -> Any:
        waits.append(delay)
        return real(0.05 if delay is not None and delay >= 60 else delay)

    async def scenario(path: Path) -> None:
        approver = HangingApprover()
        transport = InOrder(tool_call_reply("delete_file", path="old.txt"), text_reply("gave up"))
        async with rig(
            path,
            orders="approval_wait_minutes = 2",
            now=at(24, 9, 0, 30),
            approver=approver,
            transport=transport,
        ) as r:
            (r.work / "old.txt").write_text("x")
            r.add()
            monkeypatch.setattr(asyncio, "timeout", spy)
            await r.scheduler.tick()
            await r.idle()
            assert 120 in waits
            assert approver.requests[0].agent == "order morning"
            assert (r.work / "old.txt").exists()
            assert r.runtime.tasks.recent(USER, 1)[0].status == Succeeded("gave up")

    run(scenario, tmp_path)


# SCHED 21: audit


def test_sched_21_the_run_is_audited_and_its_records_name_the_order(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30)) as r:
            order = r.add()
            await r.scheduler.tick()
            await r.idle()
            task = r.runtime.tasks.recent(USER, 1)[0]
            events = r.runtime.audit.for_task(task.id)
            assert events[0].kind == "task_started"
            assert events[-1].kind == "task_finished"
            assert events[0].detail["order"] == str(order.id)
            assert events[0].detail["order_name"] == "morning"

    run(scenario, tmp_path)


def test_sched_21_a_missed_time_is_audited_with_no_task_and_never_run(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 10, 30)) as r:
            order = r.add()
            await r.scheduler.tick()
            assert r.transport.sent == []
            (event,) = r.events("order_run_skipped")
            assert event.task is None
            assert (event.actor.kind, event.user, event.outcome) == ("system", USER, "ok")
            assert event.detail == {
                "order": str(order.id),
                "scheduled": NINE.millis,
                "reason": "missed",
            }
            state = r.store.state(order.id)
            assert (state.last_outcome, state.last_scheduled) == (RunOutcome.MISSED, NINE)
            assert r.store.tokens_since(USER, Timestamp(0)) == 0
            await r.scheduler.tick()
            assert len(r.events("order_run_skipped")) == 1

    run(scenario, tmp_path)


def test_sched_21_of_several_missed_times_the_newest_runs_and_the_rest_are_audited(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(26, 9, 30)) as r:
            r.add()
            await r.scheduler.tick()
            await r.idle()
            skipped = [
                (e.detail["scheduled"], e.detail["reason"]) for e in r.events("order_run_skipped")
            ]
            assert skipped == [(NINE.millis, "missed"), (NINE.millis + DAY, "missed")]
            assert len(r.runtime.tasks.recent(USER, 5)) == 1

    run(scenario, tmp_path)


def test_sched_21_a_due_order_beyond_the_parallel_limit_is_skipped_and_audited(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        transport = Held(text_reply("done"))
        async with rig(
            path, orders="max_parallel = 1", now=at(24, 9, 0, 30), transport=transport
        ) as r:
            r.add("first")
            r.add("second")
            await r.scheduler.tick()
            (event,) = r.events("order_run_skipped")
            assert event.detail["reason"] == "too many runs"
            outcomes = {o.name: r.store.state(o.id).last_outcome for o in r.store.list(USER)}
            assert outcomes == {"first": None, "second": RunOutcome.SKIPPED}
            assert len(r.scheduler.running) == 1
            transport.release.set()
            await r.idle()

    run(scenario, tmp_path)


def test_sched_21_the_next_time_of_an_order_still_running_is_skipped(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        transport = Held(text_reply("done"))
        async with rig(path, now=at(24, 9, 0, 30), transport=transport) as r:
            r.add("often", "every 15 minutes", created=at(24, 8, 45))
            await r.scheduler.tick()
            r.clock.set(at(24, 9, 15, 30))
            await r.scheduler.tick()
            reasons = [e.detail["reason"] for e in r.events("order_run_skipped")]
            assert reasons == ["still running"]
            transport.release.set()
            await r.idle()
            await r.scheduler.tick()
            assert len(r.events("order_run_skipped")) == 1
            assert len(r.runtime.tasks.recent(USER, 5)) == 1
            state = r.store.state(r.store.list(USER)[0].id)
            assert (state.last_outcome, state.last_scheduled) == (
                RunOutcome.SUCCEEDED,
                at(24, 9, 15),
            )

    run(scenario, tmp_path)


def test_sched_21_when_the_token_budget_is_used_up_runs_are_skipped_and_the_user_is_told_once(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, orders="daily_token_budget = 10", now=at(24, 9, 0, 30)) as r:
            spender = r.add("spender")
            r.store.record_run(spender.id, at(24, 1), RunOutcome.SUCCEEDED, 50, at(24, 9))
            r.add("first")
            r.add("second")
            await r.scheduler.tick()
            reasons = [e.detail["reason"] for e in r.events("order_run_skipped")]
            assert reasons == ["budget"] * 3
            assert r.transport.sent == []
            notes = [line for line in r.said if "budget" in line]
            assert len(notes) == 1
            r.clock.set(at(25, 9, 0, 30))
            await r.scheduler.tick()
            assert len([line for line in r.said if "budget" in line]) == 1

    run(scenario, tmp_path)


def test_sched_21_if_the_audit_log_cannot_be_written_the_run_does_not_start(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30)) as r:
            r.add()
            r.runtime.audit.close()
            await r.scheduler.tick()
            await r.idle()
            assert r.transport.sent == []

    run(scenario, tmp_path)


def test_sched_21_an_order_with_three_failures_in_a_row_is_paused_audited_and_the_user_told(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30)) as r:
            order = r.add()
            for day in (21, 22, 23):
                r.store.record_run(order.id, at(day, 9), RunOutcome.FAILED, 0, at(day, 9))
            await r.scheduler.tick()
            assert r.transport.sent == []
            (event,) = r.events("order_paused")
            assert event.actor.kind == "system"
            assert event.task is None
            assert event.detail["order"] == str(order.id)
            assert event.detail["name"] == "morning"
            assert "3" in str(event.detail["reason"])
            assert r.store.find(USER, "morning") is not None
            assert not r.store.list(USER)[0].enabled
            assert any("morning" in line and "paused" in line for line in r.said)

    run(scenario, tmp_path)


def test_sched_21_a_failed_run_is_recorded_as_failed(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 0, 30), transport=FixtureTransport(fails=True)) as r:
            order = r.add()
            await r.scheduler.tick()
            await r.idle()
            assert r.store.state(order.id).last_outcome is RunOutcome.FAILED
            assert r.store.state(order.id).failures == 1
            assert "failed" in r.said[-1]

    run(scenario, tmp_path)


def test_sched_21_a_paused_order_does_not_hide_the_next_order_from_the_wake_up_time(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 8, 59, 30), sleeps=1) as r:
            r.add("off")
            r.store.set_enabled(USER, "off", False)
            r.add("on")
            r.scheduler.start()
            async with asyncio.timeout(10):
                while not r.sleep.requested:
                    await asyncio.sleep(0.01)
            assert r.sleep.requested == [30.0]

    run(scenario, tmp_path)


def test_sched_21_a_record_that_cannot_be_written_is_told_once_and_nothing_is_recorded(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 10, 30)) as r:
            order = r.add()
            r.runtime.audit.close()
            await r.scheduler.tick()
            await r.scheduler.tick()
            assert len([line for line in r.said if line.startswith("orders:")]) == 1
            assert r.store.state(order.id).last_scheduled is None

    run(scenario, tmp_path)


def test_sched_21_the_budget_notice_comes_again_after_orders_ran_again(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, orders="daily_token_budget = 10", now=at(24, 9, 0, 30)) as r:
            order = r.add("daily")
            r.store.record_run(order.id, at(24, 1), RunOutcome.SUCCEEDED, 50, at(24, 9))
            await r.scheduler.tick()
            r.clock.set(at(26, 9, 0, 30))  # a day later the tokens no longer count
            await r.scheduler.tick()
            await r.idle()
            assert r.store.state(order.id).last_outcome is RunOutcome.SUCCEEDED
            r.store.record_run(order.id, at(26, 9), RunOutcome.SUCCEEDED, 50, at(27, 8))
            r.clock.set(at(27, 9, 0, 30))
            await r.scheduler.tick()
            assert len([line for line in r.said if "budget" in line]) == 2

    run(scenario, tmp_path)


def test_sched_20_the_wake_up_time_of_an_interval_order_counts_from_its_creation(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        async with rig(path, now=at(24, 9, 14, 30), sleeps=1) as r:
            r.add("often", "every 15 minutes", created=at(24, 9))
            r.scheduler.start()
            async with asyncio.timeout(10):
                while not r.sleep.requested:
                    await asyncio.sleep(0.01)
            assert r.sleep.requested == [30.0]

    run(scenario, tmp_path)


# SCHED 23: the kill switch


def test_sched_23_cancelling_all_runs_stops_them_at_once_and_records_them_cancelled(
    tmp_path: Path,
) -> None:
    async def scenario(path: Path) -> None:
        transport = Held(text_reply("done"))
        async with rig(path, now=at(24, 9, 0, 30), transport=transport) as r:
            first, second = r.add("first"), r.add("second")
            await r.scheduler.tick()
            assert len(r.scheduler.running) == 2
            await r.scheduler.cancel_all()
            assert r.scheduler.running == frozenset()
            assert r.store.tokens_since(USER, Timestamp(0)) == 0
            for order in (first, second):
                assert r.store.state(order.id).last_outcome is RunOutcome.CANCELLED
            for task in r.runtime.tasks.recent(USER, 5):
                assert task.status == Cancelled()
                finished = r.runtime.audit.for_task(task.id)[-1]
                assert finished.kind == "task_finished"
                assert finished.detail["reason"] == "cancelled by user"
            assert all("cancelled" in line for line in r.said[2:])

    run(scenario, tmp_path)


def test_sched_23_closing_the_scheduler_cancels_runs_and_starts_no_more(tmp_path: Path) -> None:
    async def scenario(path: Path) -> None:
        transport = Held(text_reply("done"))
        async with rig(path, now=at(24, 9, 0, 30), transport=transport) as r:
            order = r.add()
            await r.scheduler.tick()
            await r.scheduler.close()
            assert r.store.state(order.id).last_outcome is RunOutcome.CANCELLED
            r.clock.set(at(25, 9, 0, 30))
            await r.scheduler.tick()
            assert len(r.runtime.tasks.recent(USER, 5)) == 1

    run(scenario, tmp_path)


def seed_and_fake(
    orders: Sequence[tuple[str, str]], now: Timestamp, sleeps: int | None = 0
) -> type[ChatApp]:
    """A chat that opens with these orders stored, the clock at `now` and no real waiting."""

    class Seeded(ChatApp):
        def __init__(self, **kwargs: Any) -> None:
            runtime: Runtime = kwargs["runtime"]
            clock = FixedClock(now)
            runtime.clock = clock
            store = SqliteOrderStore(kwargs["home"] / "agentos.db", runtime.redactor)
            for name, text in orders:
                store.add(
                    StandingOrder.new(
                        USER, name, text, "every day at 09:00", "UTC", FixedClock(CREATED)
                    )
                )
            store.close()
            super().__init__(order_sleep=FakeSleep(clock, sleeps), **kwargs)

    return Seeded


def test_sched_20_the_chat_runs_a_due_order_and_shows_one_line_at_each_end(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await until(lambda: any("succeeded" in t for t in chat.texts("notice")), chat)
        lines = [t for t in chat.texts("notice") if "morning" in t]
        assert len(lines) == 2
        assert not chat.app.busy
        assert chat.runtime.tasks.recent(chat.runtime.user, 5)[0].origin.__class__ is FromOrder

    drive(
        tmp_path,
        scenario,
        app_class=seed_and_fake([("morning", "read my mail")], at(24, 9, 0, 30)),
    )


def test_sched_23_closing_the_chat_cancels_an_order_run_in_progress(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await until(lambda: len(chat.runtime.tasks.recent(chat.runtime.user, 5)) == 1, chat)
        await chat.app.leave()
        task = chat.runtime.tasks.recent(chat.runtime.user, 5)[0]
        assert task.status == Cancelled()

    drive(
        tmp_path,
        scenario,
        Held(text_reply("done")),
        app_class=seed_and_fake([("morning", "read my mail")], at(24, 9, 0, 30)),
    )


def test_sched_20_the_chat_with_orders_turned_off_starts_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.pilot.pause(0.3)
        assert chat.runtime.tasks.recent(chat.runtime.user, 5) == []

    drive(
        tmp_path,
        scenario,
        app_class=seed_and_fake([("morning", "read my mail")], at(24, 9, 0, 30)),
        config=CHAT_CONFIG + "[orders]\nenabled = false\n",
    )


def test_sched_20_agentos_run_never_starts_an_order(tmp_path: Path) -> None:
    term = configured(tmp_path)
    day_ago = Timestamp(int(time.time() * 1000) - DAY)
    order = StandingOrder.new(
        USER, "often", "do the order thing", "every 15 minutes", "UTC", FixedClock(day_ago)
    )
    store = SqliteOrderStore(term.agentos / "agentos.db", Redactor([]))
    store.add(order)
    assert term.run("run", "say hello") == 0
    assert len(term.transport.sent) == 1
    state = store.state(order.id)
    store.close()
    assert state.last_scheduled is None
    tasks = SqliteTaskStore(term.agentos / "agentos.db", Redactor([]))
    found = tasks.recent(USER, 5)
    tasks.close()
    assert [(t.input, t.origin) for t in found] == [("say hello", UserCommand(Channel.CLI))]
