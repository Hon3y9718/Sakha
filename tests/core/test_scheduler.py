from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, tzinfo
from uuid import UUID, uuid7
from zoneinfo import ZoneInfo

from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.ids import UserId
from agentos.core.orders import OrderState, RunOutcome, StandingOrder
from agentos.core.scheduler import Limits, Skip, SkipReason, due
from agentos.core.time import Timestamp

MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR
T0 = 1_766_000_000_000
NEW_YORK = ZoneInfo("America/New_York")
LIMITS = Limits(catch_up_minutes=30, max_parallel=4, daily_token_budget=1_000)
NEW = OrderState(None, None, 0)


def zones(name: str) -> tzinfo:
    return NEW_YORK if name == "America/New_York" else UTC


def order(
    schedule: str = "every 60 minutes",
    created: int = T0,
    enabled: bool = True,
    zone: str = "UTC",
) -> StandingOrder:
    return StandingOrder(
        uuid7(), UserId("alice"), "job", "do it", schedule, zone, enabled, Timestamp(created)
    )


def run(
    orders: Sequence[StandingOrder],
    now: int,
    states: dict[UUID, OrderState] | None = None,
    running: frozenset[UUID] = frozenset(),
    limits: Limits = LIMITS,
    tokens: Sequence[tuple[Timestamp, int]] = (),
):
    return due(
        orders,
        states if states is not None else {o.id: NEW for o in orders},
        Timestamp(now),
        running,
        limits,
        zones=zones,
        token_runs=tokens,
    )


def test_sched_11_an_order_starts_once_its_time_has_come_and_not_before() -> None:
    o = order()
    assert run([o], T0 + HOUR - 1).start == ()
    result = run([o], T0 + HOUR)
    assert [(s.order, s.scheduled) for s in result.start] == [(o, Timestamp(T0 + HOUR))]
    assert result.skipped == ()


def test_sched_11_a_paused_order_never_starts_or_records_anything() -> None:
    o = order(enabled=False)
    result = run([o], T0 + 50 * HOUR)
    assert result.start == ()
    assert result.skipped == ()
    assert result.to_pause == ()


def test_sched_11_a_time_already_handled_does_not_start_again() -> None:
    o = order()
    state = OrderState(Timestamp(T0 + HOUR), RunOutcome.SUCCEEDED, 0)
    assert run([o], T0 + HOUR + 5, {o.id: state}).start == ()
    assert len(run([o], T0 + 2 * HOUR, {o.id: state}).start) == 1


def test_sched_11_the_clock_going_backwards_starts_nothing() -> None:
    o = order()
    state = OrderState(Timestamp(T0 + 5 * HOUR), RunOutcome.SUCCEEDED, 0)
    result = run([o], T0 + HOUR, {o.id: state})
    assert result.start == ()
    assert result.skipped == ()


def test_sched_11_wall_clock_times_are_read_in_the_orders_zone() -> None:
    # 08:30 in New York in December is 13:30 UTC.
    o = order("every day at 08:30", created=T0, zone="America/New_York")
    midnight = T0 - T0 % DAY
    result = run([o], midnight + DAY + 13 * HOUR + 31 * MINUTE)
    assert [s.scheduled.millis for s in result.start] == [midnight + DAY + 13 * HOUR + 30 * MINUTE]


def test_sched_11_times_that_fell_while_paused_are_never_run_or_recorded() -> None:
    o = order()
    resumed = OrderState(None, None, 0, Timestamp(T0 + 10 * HOUR + 10 * MINUTE))
    result = run([o], T0 + 11 * HOUR + 5 * MINUTE, {o.id: resumed})
    assert [s.scheduled.millis for s in result.start] == [T0 + 11 * HOUR]
    assert result.skipped == ()


def test_sched_11_interval_times_stay_on_the_creation_anchor_after_a_resume() -> None:
    o = order("every 45 minutes")
    resumed = OrderState(None, None, 0, Timestamp(T0 + 100 * MINUTE))
    result = run([o], T0 + 140 * MINUTE, {o.id: resumed})
    assert [s.scheduled.millis for s in result.start] == [T0 + 135 * MINUTE]


@st.composite
def fleets(draw: st.DrawFn) -> list[StandingOrder]:
    schedules = st.sampled_from(
        ["every 15 minutes", "every 2 hours", "every day at 08:30", "every weekday at 23:59"]
    )
    return [
        order(
            draw(schedules),
            created=T0 + draw(st.integers(-3 * DAY, 3 * DAY)),
            enabled=draw(st.booleans()),
            zone=draw(st.sampled_from(["UTC", "America/New_York"])),
        )
        for _ in range(draw(st.integers(1, 4)))
    ]


@given(
    fleets(),
    st.lists(st.integers(-10 * DAY, 20 * DAY), min_size=1, max_size=12),
)
@settings(max_examples=150, deadline=None)
def test_sched_11_no_time_starts_early_or_twice_whatever_the_clock_does(
    orders: list[StandingOrder], offsets: list[int]
) -> None:
    states = {o.id: NEW for o in orders}
    handled: dict[UUID, set[int]] = {o.id: set() for o in orders}
    for offset in offsets:
        now = T0 + offset
        result = run(orders, now, states)
        for s in result.start:
            assert s.order.enabled
            assert s.scheduled.millis <= now
            assert s.scheduled.millis > s.order.created_at.millis
        records = [(s.order.id, s.scheduled) for s in result.start]
        records += [(k.order.id, k.scheduled) for k in result.skipped]
        for order_id, scheduled in records:
            assert scheduled.millis not in handled[order_id]
            handled[order_id].add(scheduled.millis)
            before = states[order_id]
            newest = max(
                scheduled.millis,
                before.last_scheduled.millis if before.last_scheduled else scheduled.millis,
            )
            states[order_id] = OrderState(
                Timestamp(newest), RunOutcome.SUCCEEDED, 0, before.resumed_at
            )


@given(st.integers(2, 400), st.integers(0, 120), st.integers(0, 1440))
def test_sched_12_any_number_of_missed_times_gives_at_most_one_run(
    missed: int, late_minutes: int, catch_up: int
) -> None:
    o = order()
    now = T0 + missed * HOUR + late_minutes * MINUTE % HOUR
    result = run([o], now, limits=Limits(catch_up, 4, 1_000))
    assert len(result.start) <= 1
    handled = len(result.start) + len(result.skipped)
    assert handled == missed
    assert all(k.reason is SkipReason.MISSED for k in result.skipped)


def test_sched_12_the_newest_missed_time_runs_now_and_the_older_ones_are_missed() -> None:
    o = order()
    result = run([o], T0 + 10 * HOUR + 20 * MINUTE)
    assert [s.scheduled.millis for s in result.start] == [T0 + 10 * HOUR]
    assert [k.scheduled.millis for k in result.skipped] == [T0 + h * HOUR for h in range(1, 10)]
    assert {k.reason for k in result.skipped} == {SkipReason.MISSED}


def test_sched_12_when_even_the_newest_is_older_than_the_window_nothing_runs() -> None:
    o = order()
    result = run([o], T0 + 10 * HOUR + 31 * MINUTE)
    assert result.start == ()
    assert len(result.skipped) == 10
    assert {k.reason for k in result.skipped} == {SkipReason.MISSED}


def test_sched_12_a_scheduler_waking_a_moment_late_with_no_catch_up_still_runs() -> None:
    o = order()
    limits = Limits(catch_up_minutes=0, max_parallel=4, daily_token_budget=1_000)
    assert len(run([o], T0 + HOUR + 59_000, limits=limits).start) == 1
    assert run([o], T0 + HOUR + MINUTE + 1, limits=limits).start == ()


def test_sched_13_a_running_order_skips_its_next_time() -> None:
    o = order()
    result = run([o], T0 + HOUR, running=frozenset({o.id}))
    assert result.start == ()
    assert [(k.scheduled.millis, k.reason) for k in result.skipped] == [
        (T0 + HOUR, SkipReason.STILL_RUNNING)
    ]


def test_sched_13_only_max_parallel_runs_go_at_once_and_the_rest_are_skipped() -> None:
    orders = [order() for _ in range(3)]
    limits = Limits(30, 2, 1_000)
    result = run(orders, T0 + HOUR, limits=limits)
    assert [s.order for s in result.start] == orders[:2]
    assert [(k.order, k.reason) for k in result.skipped] == [(orders[2], SkipReason.TOO_MANY_RUNS)]


def test_sched_13_runs_already_going_count_toward_max_parallel() -> None:
    orders = [order() for _ in range(3)]
    busy = frozenset({orders[2].id})
    result = run(orders, T0 + HOUR, running=busy, limits=Limits(30, 2, 1_000))
    assert len(result.start) == 1
    assert [k.reason for k in result.skipped] == [
        SkipReason.TOO_MANY_RUNS,
        SkipReason.STILL_RUNNING,
    ]


def test_sched_14_a_used_up_budget_starts_nothing_and_each_time_is_skipped() -> None:
    orders = [order(), order()]
    result = run(orders, T0 + HOUR, tokens=[(Timestamp(T0 + 10), 1_000)])
    assert result.start == ()
    assert [k.reason for k in result.skipped] == [SkipReason.BUDGET] * 2


def test_sched_14_budget_left_lets_runs_start() -> None:
    result = run([order()], T0 + HOUR, tokens=[(Timestamp(T0 + 10), 999)])
    assert len(result.start) == 1


def test_sched_14_runs_older_than_24_hours_do_not_count() -> None:
    now = T0 + 30 * HOUR
    old = [(Timestamp(now - DAY - 1), 5_000)]
    assert len(run([order()], now, tokens=old).start) == 1
    edge = [(Timestamp(now - DAY), 1_000)]
    assert run([order()], now, tokens=edge).start == ()


def test_sched_14_runs_dated_after_now_still_count() -> None:
    result = run([order()], T0 + HOUR, tokens=[(Timestamp(T0 + 9 * DAY), 1_000)])
    assert result.start == ()
    assert [k.reason for k in result.skipped] == [SkipReason.BUDGET]


@given(
    st.lists(st.tuples(st.integers(-3 * DAY, 3 * DAY), st.integers(0, 600)), max_size=10),
    st.integers(1, 2_000),
)
def test_sched_14_runs_start_only_while_the_last_24_hours_are_under_budget(
    runs: list[tuple[int, int]], budget: int
) -> None:
    now = T0 + HOUR
    used = sum(t for at, t in runs if T0 + at >= now - DAY)
    result = run(
        [order()],
        now,
        limits=Limits(30, 4, budget),
        tokens=[(Timestamp(T0 + at), t) for at, t in runs],
    )
    assert (len(result.start) == 1) == (used < budget)


def test_sched_15_an_order_with_three_failures_in_a_row_is_to_pause_and_does_not_start() -> None:
    o = order()
    result = run([o], T0 + HOUR, {o.id: OrderState(None, RunOutcome.FAILED, 3)})
    assert result.to_pause == (o,)
    assert result.start == ()


def test_sched_15_two_failures_still_run_and_a_paused_order_is_not_paused_again() -> None:
    o, paused = order(), order(enabled=False)
    states = {
        o.id: OrderState(None, RunOutcome.FAILED, 2),
        paused.id: OrderState(None, RunOutcome.FAILED, 3),
    }
    result = run([o, paused], T0 + HOUR, states)
    assert len(result.start) == 1
    assert result.to_pause == ()


def test_sched_11_orders_with_nothing_due_paused_or_failing_do_not_hide_later_ones() -> None:
    paused = order(enabled=False)
    failing = order()
    quiet = order("every 2 hours")
    ready = order()
    states = {o.id: NEW for o in (paused, quiet, ready)}
    states[failing.id] = OrderState(None, RunOutcome.FAILED, 3)
    result = run([paused, failing, quiet, ready], T0 + HOUR, states)
    assert [s.order for s in result.start] == [ready]
    assert result.to_pause == (failing,)


def test_sched_11_a_stored_short_interval_still_schedules() -> None:
    result = run([order("every 1 minute")], T0 + 5 * MINUTE)
    assert [s.scheduled.millis for s in result.start] == [T0 + 5 * MINUTE]


def test_sched_12_a_run_exactly_at_the_end_of_the_catch_up_window_still_runs() -> None:
    assert len(run([order()], T0 + HOUR + 30 * MINUTE).start) == 1


def test_sched_13_skips_name_the_order_and_the_time_for_every_reason() -> None:
    a, b = order(), order()
    result = run([a, b], T0 + HOUR, running=frozenset({a.id}), limits=Limits(30, 1, 1_000))
    assert result.skipped == (
        Skip(a, Timestamp(T0 + HOUR), SkipReason.STILL_RUNNING),
        Skip(b, Timestamp(T0 + HOUR), SkipReason.TOO_MANY_RUNS),
    )
    spent = run([a], T0 + HOUR, tokens=[(Timestamp(T0), 1_000)])
    assert spent.skipped == (Skip(a, Timestamp(T0 + HOUR), SkipReason.BUDGET),)
