"""Deciding which standing orders run now. Pure: the caller records what it returns."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import tzinfo
from enum import Enum
from uuid import UUID

from agentos.core.orders import OrderState, StandingOrder
from agentos.core.schedule import next_run, parse_schedule
from agentos.core.time import Timestamp

FAILURES_BEFORE_PAUSE = 3
_MINUTE = 60_000
_DAY = 24 * 60 * _MINUTE


@dataclass(frozen=True, slots=True)
class Limits:
    """The user's limits on order runs."""

    catch_up_minutes: int  # a run missed by more than this is dropped; never under 1
    max_parallel: int
    daily_token_budget: int


class SkipReason(Enum):
    """Why a scheduled time was not run."""

    MISSED = "missed"
    STILL_RUNNING = "still running"
    TOO_MANY_RUNS = "too many runs"
    BUDGET = "budget"


@dataclass(frozen=True, slots=True)
class Start:
    """Run this order now for this scheduled time."""

    order: StandingOrder
    scheduled: Timestamp


@dataclass(frozen=True, slots=True)
class Skip:
    """Record this scheduled time as handled without running it."""

    order: StandingOrder
    scheduled: Timestamp
    reason: SkipReason


@dataclass(frozen=True, slots=True)
class Decision:
    """What to do now. Each order's recorded times, in order, end with its newest one."""

    start: tuple[Start, ...]
    skipped: tuple[Skip, ...]
    to_pause: tuple[StandingOrder, ...]


def _times(
    order: StandingOrder, state: OrderState, now: Timestamp, zone: tzinfo
) -> list[Timestamp]:
    """Scheduled times after the last handled one and after the last resume, up to `now`."""
    schedule = parse_schedule(order.schedule, min_interval_minutes=1)
    after = max(order.created_at, state.resumed_at or order.created_at)
    if state.last_scheduled is not None:
        after = max(after, state.last_scheduled)
    found: list[Timestamp] = []
    while (moment := next_run(schedule, after, zone, order.created_at)) is not None:
        if moment > now:
            break
        found.append(moment)
        after = moment
    return found


def due(
    orders: Sequence[StandingOrder],
    states: Mapping[UUID, OrderState],
    now: Timestamp,
    running: Collection[UUID],
    limits: Limits,
    *,
    zones: Callable[[str], tzinfo],
    token_runs: Sequence[tuple[Timestamp, int]],
) -> Decision:
    """Decides which orders start now and which scheduled times are skipped.

    `running` holds the ids of order runs still going. `token_runs` holds (start time, tokens)
    of recent order runs; those started in the last 24 hours, or dated after `now`, are summed
    against the daily budget.
    """
    window = max(limits.catch_up_minutes, 1) * _MINUTE
    used = sum(tokens for at, tokens in token_runs if at.millis >= now.millis - _DAY)
    going = len(running)
    start: list[Start] = []
    skipped: list[Skip] = []
    to_pause: list[StandingOrder] = []
    for order in orders:
        if not order.enabled:
            continue
        state = states[order.id]
        if state.failures >= FAILURES_BEFORE_PAUSE:
            to_pause.append(order)
            continue
        times = _times(order, state, now, zones(order.zone))
        if not times:
            continue
        newest = times[-1]
        skipped += [Skip(order, t, SkipReason.MISSED) for t in times[:-1]]
        if now.millis - newest.millis > window:
            skipped.append(Skip(order, newest, SkipReason.MISSED))
        elif order.id in running:
            skipped.append(Skip(order, newest, SkipReason.STILL_RUNNING))
        elif used >= limits.daily_token_budget:
            skipped.append(Skip(order, newest, SkipReason.BUDGET))
        elif going >= limits.max_parallel:
            skipped.append(Skip(order, newest, SkipReason.TOO_MANY_RUNS))
        else:
            start.append(Start(order, newest))
            going += 1
    return Decision(tuple(start), tuple(skipped), tuple(to_pause))
