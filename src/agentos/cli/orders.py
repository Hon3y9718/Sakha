"""`agentos orders` and `/orders`: add, list, pause, resume and delete standing orders.

Only these commands change an order; no tool the model is offered can. Every change is written to
the audit log first, and nothing changes if that fails.
"""

from __future__ import annotations

import os
import shlex
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from textual.app import App

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.home import DATABASE_NAME
from agentos.cli.runtime import Runtime, StartupError, find_key
from agentos.cli.scheduler import OrderScheduler
from agentos.cli.startup import Env, load_config, open_home, secret_store
from agentos.core.audit import Actor, AuditError, AuditEvent, AuditLog
from agentos.core.config import Config
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.orders import OrderError, OrderStore, OrderStoreError, StandingOrder
from agentos.core.schedule import ScheduleError, next_run, parse_schedule
from agentos.core.secrets import Redactor
from agentos.core.time import Clock, SystemClock, Timestamp
from agentos.store.audit import SqliteAuditLog
from agentos.store.orders import SqliteOrderStore

LOCALTIME = Path("/etc/localtime")
ACTOR = Actor("user", "cli")
UPCOMING = 3
USAGE = (
    "usage: orders [list | add NAME SCHEDULE TEXT | pause NAME | pause --all | resume NAME"
    " | delete NAME]"
)
_YES = frozenset({"y", "yes"})
_NO_ZONE = "this machine's time zone could not be found, so UTC is used"


# each action: how many words follow it, and what it needs said in words
_ACTIONS = {
    "list": (0, "takes no arguments"),
    "add": (3, "needs NAME SCHEDULE TEXT"),
    "pause": (1, "needs NAME or --all"),
    "resume": (1, "needs one NAME"),
    "delete": (1, "needs one NAME"),
}


def usage_reason(words: Sequence[str]) -> str | None:
    """The one line saying why the words are not an orders command; None if their shape is right."""
    if not words:
        return None
    if words[0] not in _ACTIONS:
        return f"unknown action for orders: {words[0]}"
    count, need = _ACTIONS[words[0]]
    return None if len(words) - 1 == count else f"orders {words[0]} {need}"


class OrdersUsageError(Exception):
    """The words are not an orders command, or name no order. The message is safe to print."""


@dataclass(frozen=True, slots=True)
class Change:
    """One change to one order, ready to make once the user agrees (if it needs asking)."""

    kind: str  # the audit event: order_created, order_paused, order_resumed or order_deleted
    order: StandingOrder
    ask: tuple[str, str] | None  # (title, question); None when no question is needed
    done: str


@dataclass(frozen=True, slots=True)
class Plan:
    """What to show the user, and the changes to make after that (none for a plain listing)."""

    lines: tuple[str, ...]
    changes: tuple[Change, ...]


def split_words(arguments: str) -> list[str]:
    """The words of a typed `/orders` line; quotes keep a name, schedule or text together."""
    try:
        return shlex.split(arguments)
    except ValueError:
        raise OrdersUsageError(f"{USAGE}\n(a quote was not closed)") from None


def machine_zone(environ: Mapping[str, str], localtime: Path = LOCALTIME) -> str | None:
    """The machine's own IANA zone name from TZ or the system's localtime link; None if unknown."""
    named = environ.get("TZ", "").removeprefix(":")
    _, _, linked = os.path.realpath(localtime).rpartition("zoneinfo/")
    for name in (named, linked):
        try:
            ZoneInfo(name)
        except KeyError, ValueError, OSError:
            continue
        return name
    return None


def _moment(at: Timestamp, zone: ZoneInfo) -> str:
    return datetime.fromtimestamp(at.millis // 1000, zone).strftime("%Y-%m-%d %H:%M")


def _upcoming(order: StandingOrder, now: Timestamp, count: int) -> list[str]:
    schedule, zone = parse_schedule(order.schedule), ZoneInfo(order.zone)
    found: list[str] = []
    after = now
    while len(found) < count and (run := next_run(schedule, after, zone, order.created_at)):
        found.append(_moment(run, zone))
        after = run
    return found


def _listing(store: OrderStore, user: UserId, now: Timestamp) -> tuple[str, ...]:
    orders = store.list(user)
    if not orders:
        return ("no standing orders",)
    lines: list[str] = []
    for order in orders:
        outcome = store.state(order.id).last_outcome
        coming = _upcoming(order, now, 1) if order.enabled else []
        lines.append(
            f"{escape_for_display(order.name)}  {order.schedule}  "
            f"{escape_for_display(order.zone)}  "
            f"{'active' if order.enabled else 'paused'}  next {coming[0] if coming else '-'}  "
            f"last {outcome.value if outcome else 'never run'}"
        )
    return tuple(lines)


def _existing(store: OrderStore, user: UserId, name: str) -> StandingOrder:
    found = store.find(user, name)
    if found is None:
        raise OrdersUsageError(f"there is no order named {escape_for_display(name)!r}")
    return found


def _new_order(
    store: OrderStore,
    user: UserId,
    clock: Clock,
    zone: str | None,
    words: Sequence[str],
    min_interval_minutes: int,
) -> Plan:
    name, schedule, text = words
    if store.find(user, name) is not None:
        raise OrdersUsageError(f"there is already an order named {escape_for_display(name)!r}")
    try:
        parse_schedule(schedule, min_interval_minutes=min_interval_minutes)
    except ScheduleError as error:
        raise OrdersUsageError(f"the schedule is not acceptable: {error}") from None
    try:
        order = StandingOrder.new(user, name, text, schedule, zone or "UTC", clock)
    except OrderError as error:
        raise OrdersUsageError(escape_for_display(str(error))) from None
    shown = [
        f"order: {escape_for_display(name)}",
        f"schedule: {order.schedule}",
        f"zone: {order.zone}",
        "next runs:",
        *(f"  {moment}" for moment in _upcoming(order, clock.now(), UPCOMING)),
        f"text: {escape_for_display(text)}",
    ]
    if zone is None:
        shown.insert(0, _NO_ZONE)
    ask = ("Add this order?", "It will run by itself on that schedule. Add it?")
    return Plan(tuple(shown), (Change("order_created", order, ask, f"added {order.name}"),))


def _pause(order: StandingOrder) -> Change:
    return Change("order_paused", order, None, f"paused {order.name}")


def plan(
    words: Sequence[str],
    store: OrderStore,
    user: UserId,
    clock: Clock,
    zone: str | None,
    min_interval_minutes: int = 15,
) -> Plan:
    """Reads the words and says what to show and what to change; raises `OrdersUsageError`."""
    match list(words):
        case [] | ["list"]:
            return Plan(_listing(store, user, clock.now()), ())
        case ["add", *rest] if len(rest) == 3:
            return _new_order(store, user, clock, zone, rest, min_interval_minutes)
        case ["pause", "--all"]:
            return Plan((), tuple(_pause(order) for order in store.list(user) if order.enabled))
        case ["pause", name]:
            return Plan((), (_pause(_existing(store, user, name)),))
        case ["resume", name]:
            order = _existing(store, user, name)
            return Plan((), (Change("order_resumed", order, None, f"resumed {name}"),))
        case ["delete", name]:
            order = _existing(store, user, name)
            ask = (
                "Delete this order?",
                f"Delete {name}? Its past tasks and audit records stay.",
            )
            return Plan((), (Change("order_deleted", order, ask, f"deleted {name}"),))
        case _:
            raise OrdersUsageError(USAGE)


def apply(change: Change, store: OrderStore, audit: AuditLog, clock: Clock) -> None:
    """Records the change in the audit log, then makes it. Raises if either cannot be done."""
    order = change.order
    detail: JsonObject = {
        "order": str(order.id),
        "name": order.name,
        "schedule": order.schedule,
        "zone": order.zone,
    }
    if change.kind == "order_created":
        detail["text"] = order.text
    audit.append(
        AuditEvent(uuid.uuid7(), clock.now(), order.user, None, ACTOR, change.kind, "ok", detail)
    )
    match change.kind:
        case "order_created":
            store.add(order)
        case "order_paused":
            store.set_enabled(order.user, order.name, False)
        case "order_resumed":
            store.set_enabled(order.user, order.name, True, clock.now())
        case _:
            store.delete(order.user, order.name)


def _redactor(env: Env, config: Config) -> Redactor:
    try:
        found = find_key(config, secret_store(env, config))
    except StartupError:
        found = None
    return Redactor([found[0]] if found else [])


def run_orders(
    env: Env,
    words: Sequence[str],
    clock: Clock | None = None,
    localtime: Path = LOCALTIME,
) -> int:
    """`agentos orders ...`: shows what it will do, asks if it must, then does it."""
    if (reason := usage_reason(words)) is not None:
        env.err(escape_for_display(reason))
        env.err(USAGE)
        return 2
    clock = clock or SystemClock()
    home = open_home(env)
    path = home / DATABASE_NAME
    config = load_config(home)
    redactor = _redactor(env, config)
    user = UserId.local()
    with (
        closing(SqliteOrderStore(path, redactor)) as store,
        closing(SqliteAuditLog(path, redactor)) as audit,
    ):
        try:
            found = plan(
                words,
                store,
                user,
                clock,
                machine_zone(env.environ, localtime),
                config.orders.min_interval_minutes,
            )
        except OrdersUsageError as error:
            env.err(str(error))
            return 2
        for line in found.lines:
            env.out(line)
        for change in found.changes:
            if change.ask is not None:
                if not env.interactive:
                    env.err("this needs a terminal to ask you, so nothing was changed")
                    return 1
                if env.ask(f"{change.ask[1]} [y/N] ").strip().lower() not in _YES:
                    env.out("nothing was changed")
                    return 1
            apply(change, store, audit, clock)
            env.out(change.done)
        return 0


async def chat_orders(
    app: App[None],
    arguments: str,
    runtime: Runtime,
    home: Path,
    notice: Callable[[str], Awaitable[None]],
    scheduler: OrderScheduler | None = None,
) -> None:
    """`/orders ...` in the chat: the same words, with the question on a confirm screen.

    `/orders stop` is the kill switch: it pauses every order and cancels every run in progress.
    """
    path = home / DATABASE_NAME
    words = split_words(arguments)
    stop = words == ["stop"]
    try:
        with closing(SqliteOrderStore(path, runtime.redactor)) as store:
            found = plan(
                ["pause", "--all"] if stop else words,
                store,
                runtime.user,
                runtime.clock,
                machine_zone(os.environ),
                runtime.orders.min_interval_minutes,
            )
            if found.lines:
                await notice("\n".join(found.lines))
            try:
                for change in found.changes:
                    if change.ask is not None and not await app.push_screen(
                        ConfirmScreen(*change.ask), wait_for_dismiss=True
                    ):
                        await notice("Nothing was changed.")
                        return
                    apply(change, store, runtime.audit, runtime.clock)
                    await notice(change.done)
            finally:
                if stop and scheduler is not None:
                    await scheduler.cancel_all()
    except OrdersUsageError as error:
        await notice(str(error))
    except (AuditError, OrderStoreError) as error:
        await notice(f"the change was not made: {escape_for_display(str(error))}")
