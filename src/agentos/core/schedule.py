"""The schedule language for standing orders, and when a schedule next runs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo

from agentos.core.escape import escape_for_display
from agentos.core.time import Timestamp

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAYS = frozenset(range(5))
_EVERY_DAY = frozenset(range(7))
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MILLI = timedelta(milliseconds=1)
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})", re.ASCII)
_TIME = re.compile(r"(\d{1,2}):(\d{2})", re.ASCII)
_NUMBER = re.compile(r"\d+", re.ASCII)
_UNITS = {"minute": 1, "minutes": 1, "hour": 60, "hours": 60}


class ScheduleError(ValueError):
    """The text is not a schedule AgentOS understands."""


@dataclass(frozen=True, slots=True)
class Once:
    """One run at a wall-clock time in the order's zone."""

    when: datetime  # naive wall-clock time

    def __str__(self) -> str:
        w = self.when
        return f"once at {w.year:04d}-{w.month:02d}-{w.day:02d} {w.hour:02d}:{w.minute:02d}"


@dataclass(frozen=True, slots=True)
class Weekly:
    """A run at a wall-clock time on the chosen days (0 is Monday)."""

    days: frozenset[int]
    at: time

    def __str__(self) -> str:
        if self.days == _EVERY_DAY:
            names = "day"
        elif self.days == _WEEKDAYS:
            names = "weekday"
        else:
            names = ", ".join(_DAYS[d] for d in sorted(self.days))
        return f"every {names} at {self.at.hour:02d}:{self.at.minute:02d}"


@dataclass(frozen=True, slots=True)
class Interval:
    """A run every fixed number of minutes of real time."""

    minutes: int

    def __str__(self) -> str:
        if self.minutes % 60 == 0:
            hours = self.minutes // 60
            return f"every {hours} {'hour' if hours == 1 else 'hours'}"
        return f"every {self.minutes} {'minute' if self.minutes == 1 else 'minutes'}"


type Schedule = Once | Weekly | Interval


def _clock(text: str) -> time:
    match = _TIME.fullmatch(text)
    if match is None:
        raise ScheduleError("the time must look like HH:MM, for example 09:30")
    hour, minute = int(match[1]), int(match[2])
    if hour > 23:
        raise ScheduleError("the hour must be 0 to 23")
    if minute > 59:
        raise ScheduleError("the minute must be 00 to 59")
    return time(hour, minute)


def _once(words: list[str]) -> Once:
    if len(words) != 4 or words[1] != "at":
        raise ScheduleError("a one-time schedule looks like: once at 2027-03-01 09:30")
    match = _DATE.fullmatch(words[2])
    if match is None:
        raise ScheduleError("the date must look like YYYY-MM-DD")
    at = _clock(words[3])
    if not 2000 <= int(match[1]) <= 2999:
        raise ScheduleError("the year must be 2000 to 2999")
    try:
        when = datetime(int(match[1]), int(match[2]), int(match[3]), at.hour, at.minute)
    except ValueError:
        raise ScheduleError("that date does not exist") from None
    return Once(when)


def _interval(number: str, unit: str, minimum: int) -> Interval:
    if _NUMBER.fullmatch(number) is None:
        raise ScheduleError("the interval must be a whole number")
    if len(number) > 4:
        raise ScheduleError("the interval number has more than 4 digits")
    if int(number) == 0:
        raise ScheduleError("the interval must be at least 1")
    minutes = int(number) * _UNITS[unit]
    if minutes < minimum:
        raise ScheduleError(f"the interval must be at least {minimum} minutes")
    return Interval(minutes)


def _weekly(names: str, at: str) -> Weekly:
    parts = re.split(r" *, *", names)
    if parts == ["day"]:
        days = _EVERY_DAY
    elif parts == ["weekday"]:
        days = _WEEKDAYS
    else:
        chosen: list[int] = []
        for part in parts:
            if part not in _DAYS:
                raise ScheduleError(f"unknown day: {escape_for_display(part)!r}")
            if _DAYS.index(part) in chosen:
                raise ScheduleError(f"day repeated: {part}")
            chosen.append(_DAYS.index(part))
        days = frozenset(chosen)
    return Weekly(days, _clock(at))


def parse_schedule(text: str, *, min_interval_minutes: int = 15) -> Schedule:
    """Read a schedule such as `every weekday at 09:00`; raise `ScheduleError` otherwise."""
    words = [w for w in text.lower().split(" ") if w]
    if words[:1] == ["once"]:
        return _once(words)
    if words[:1] != ["every"]:
        raise ScheduleError("a schedule starts with 'once' or 'every'")
    if len(words) == 3 and words[2] in _UNITS:
        return _interval(words[1], words[2], min_interval_minutes)
    if len(words) < 4 or words[-2] != "at":
        raise ScheduleError("expected 'every <days> at HH:MM' or 'every N minutes'")
    return _weekly(" ".join(words[1:-2]), words[-1])


def _utc_millis(moment: datetime) -> Timestamp:
    return Timestamp((moment - _EPOCH) // _MILLI)


def _resolve(wall: datetime, zone: tzinfo) -> datetime:
    """The UTC moment of a wall time; a missing one moves to the first minute that exists."""
    while True:
        moment = wall.replace(tzinfo=zone).astimezone(UTC)
        if moment.astimezone(zone).replace(tzinfo=None) == wall:
            return moment
        wall += timedelta(minutes=1)


def next_run(
    schedule: Schedule, after: Timestamp, zone: tzinfo, anchor: Timestamp
) -> Timestamp | None:
    """The first run strictly after `after`, or None when there is none.

    Interval runs count real time from `anchor` (the order's creation); the others use wall
    time in `zone`. A wall time that does not exist runs at the first minute that does; one
    that happens twice runs at its first occurrence only.
    """
    if isinstance(schedule, Interval):
        step = schedule.minutes * 60_000
        k = max(1, (after.millis - anchor.millis) // step + 1)
        return Timestamp(anchor.millis + k * step)
    if isinstance(schedule, Once):
        run = _utc_millis(_resolve(schedule.when, zone))
        return run if run > after else None
    day = (_EPOCH + after.millis * _MILLI).astimezone(zone).date() - timedelta(days=1)
    while True:
        if day.weekday() in schedule.days:
            run = _utc_millis(_resolve(datetime.combine(day, schedule.at), zone))
            if run > after:
                return run
        day += timedelta(days=1)
