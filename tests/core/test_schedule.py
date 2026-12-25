from __future__ import annotations

import unicodedata
from datetime import UTC, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.schedule import (
    Interval,
    Once,
    Schedule,
    ScheduleError,
    Weekly,
    next_run,
    parse_schedule,
)
from agentos.core.time import Timestamp

NEW_YORK = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")
KOLKATA = ZoneInfo("Asia/Kolkata")
ZONES = st.sampled_from([NEW_YORK, LONDON, KOLKATA, UTC])
MINUTE = 60_000

times = st.builds(time, st.integers(0, 23), st.integers(0, 59))
weeklies = st.builds(Weekly, st.frozensets(st.integers(0, 6), min_size=1), times)
intervals = st.builds(
    Interval, st.integers(15, 9999) | st.integers(1, 9999).map(lambda hours: hours * 60)
)
onces = st.builds(
    Once,
    st.datetimes(min_value=datetime(2000, 1, 1), max_value=datetime(2999, 12, 31)).map(
        lambda d: d.replace(second=0, microsecond=0)
    ),
)
schedules = st.one_of(weeklies, intervals, onces)
instants = st.integers(0, 4_000_000_000_000).map(Timestamp)


def at(zone: tzinfo, year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> Timestamp:
    moment = datetime(year, month, day, hour, minute, tzinfo=zone)
    return Timestamp(int(moment.timestamp()) * 1000)


@st.composite
def respelled(draw: st.DrawFn, schedule: Schedule) -> str:
    """The canonical text with random case and extra plain spaces."""
    pad = st.text(" ", max_size=2)
    out = ""
    for char in str(schedule):
        out += draw(st.sampled_from([char.lower(), char.upper()]))
        if char in " ,":
            out += draw(pad) + (" " if char == " " else "")
    return draw(pad) + out + draw(pad)


@given(st.data(), schedules)
def test_sched_1_canonical_text_round_trips_and_spelling_does_not_matter(
    data: st.DataObject, schedule: Schedule
) -> None:
    assert parse_schedule(str(schedule)) == schedule
    assert parse_schedule(data.draw(respelled(schedule))) == schedule


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("once at 2027-03-01 9:05", "once at 2027-03-01 09:05"),
        ("every monday,   friday at 7:30", "every monday, friday at 07:30"),
        ("every Friday , Monday at 07:30", "every monday, friday at 07:30"),
        (
            "every sunday, saturday, monday, tuesday, wednesday, thursday, friday at 0:00",
            "every day at 00:00",
        ),
        ("every monday, tuesday, wednesday, thursday, friday at 09:00", "every weekday at 09:00"),
        ("every 120 minutes", "every 2 hours"),
        ("every 60 minutes", "every 1 hour"),
        ("every 1 hour", "every 1 hour"),
        ("every 90 minutes", "every 90 minutes"),
        ("every 24 hours", "every 24 hours"),
        ("every 9999 minutes", "every 9999 minutes"),
        ("once at 2999-12-31 23:59", "once at 2999-12-31 23:59"),
        ("once at 2000-01-01 00:00", "once at 2000-01-01 00:00"),
        ("every Weekday at 9:59", "every weekday at 09:59"),
    ],
)
def test_sched_1_canonical_form(text: str, canonical: str) -> None:
    assert str(parse_schedule(text)) == canonical


def test_sched_1_minimum_interval_can_be_lowered() -> None:
    assert parse_schedule("every 1 minute", min_interval_minutes=1) == Interval(1)
    assert str(parse_schedule("every 1 minute", min_interval_minutes=1)) == "every 1 minute"
    assert parse_schedule("every 15 minutes") == Interval(15)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("every day at 24:00", "hour"),
        ("every day at 09:60", "minute"),
        ("every day at 9:5", "HH:MM"),
        ("every day at 009:00", "HH:MM"),
        ("every funday at 09:00", "unknown day"),
        ("every monday, monday at 09:00", "repeated"),
        ("every monday, at 09:00", "unknown day"),
        ("every 0 minutes", "at least 1"),
        ("every 10000 minutes", "4 digits"),
        ("every 14 minutes", "at least 15"),
        ("every -5 minutes", "whole number"),
        ("every ٣ minutes", "whole number"),
        ("once at 2027-02-30 09:00", "does not exist"),
        ("once at 2027-13-01 09:00", "does not exist"),
        ("once at 2027-3-01 09:00", "YYYY-MM-DD"),
        ("once at 1999-12-31 23:59", "year"),
        ("once at 3000-01-01 00:00", "year"),
        ("once at 2027-03-01", "once at"),
        ("once at 2027-03-01 09:00 now", "once at"),
        ("every day at 09:00 and more", "expected"),
        ("every day", "expected"),
        ("every day at", "expected"),
        ("", "starts with"),
        ("daily at 09:00", "starts with"),
        ("every\tday at 09:00", "starts with"),
        ("every day at 09:00\n", "HH:MM"),
    ],
)
def test_sched_2_bad_text_is_refused_with_the_problem_named(text: str, problem: str) -> None:
    with pytest.raises(ScheduleError, match=problem):
        parse_schedule(text)


def _hides(text: str) -> bool:
    return any(
        unicodedata.category(c) in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
        or (unicodedata.category(c) == "Zs" and c != " ")
        for c in text
    )


@given(st.text())
def test_sched_2_any_text_is_a_schedule_or_a_clean_error(text: str) -> None:
    try:
        parse_schedule(text)
    except ScheduleError as error:
        message = str(error)
    else:
        return
    assert not _hides(message)


def test_sched_2_hiding_characters_are_never_echoed() -> None:
    with pytest.raises(ScheduleError) as caught:
        parse_schedule("every fri‮day at 09:00")
    assert "fri" in str(caught.value)
    assert not _hides(str(caught.value))


@given(schedules, instants, instants, ZONES)
def test_sched_3_next_run_is_after_and_repeated_use_always_moves_forward(
    schedule: Schedule, after: Timestamp, anchor: Timestamp, zone: tzinfo
) -> None:
    current = after
    for _ in range(4):
        found = next_run(schedule, current, zone, anchor)
        if found is None:
            assert isinstance(schedule, Once)
            return
        assert found > current
        current = found


@given(st.integers(15, 5000), instants, instants, ZONES)
def test_sched_3_interval_runs_are_exact_steps_from_the_anchor(
    minutes: int, after: Timestamp, anchor: Timestamp, zone: tzinfo
) -> None:
    step = minutes * MINUTE
    first = next_run(Interval(minutes), after, zone, anchor)
    assert first is not None
    assert (first.millis - anchor.millis) % step == 0
    assert first.millis > anchor.millis
    assert first.millis - after.millis <= step or after < anchor
    second = next_run(Interval(minutes), first, zone, anchor)
    assert second is not None
    assert second.millis - first.millis == step


def test_sched_3_interval_never_runs_at_the_anchor_itself() -> None:
    anchor = Timestamp(10 * MINUTE)
    assert next_run(Interval(15), anchor, UTC, anchor) == Timestamp(25 * MINUTE)
    assert next_run(Interval(15), Timestamp(0), UTC, anchor) == Timestamp(25 * MINUTE)


@given(weeklies, instants)
def test_sched_3_weekly_runs_fall_on_the_chosen_days_at_the_chosen_time(
    schedule: Weekly, after: Timestamp
) -> None:
    found = next_run(schedule, after, KOLKATA, Timestamp(0))
    assert found is not None
    local = datetime.fromtimestamp(found.millis / 1000, KOLKATA)
    assert local.weekday() in schedule.days
    assert local.time() == schedule.at
    # nothing earlier qualifies: the run is within a week of `after`
    assert 0 < found.millis - after.millis <= 7 * 24 * 60 * MINUTE


@given(times, instants)
def test_sched_3_daily_runs_are_24_hours_apart_without_dst(at_time: time, after: Timestamp) -> None:
    schedule = Weekly(frozenset(range(7)), at_time)
    first = next_run(schedule, after, KOLKATA, Timestamp(0))
    assert first is not None
    second = next_run(schedule, first, KOLKATA, Timestamp(0))
    assert second is not None
    assert second.millis - first.millis == 24 * 60 * MINUTE


def test_sched_3_once_runs_only_while_it_is_still_ahead() -> None:
    schedule = Once(datetime(2027, 3, 1, 9, 30))
    when = at(LONDON, 2027, 3, 1, 9, 30)
    assert next_run(schedule, Timestamp(when.millis - 1), LONDON, Timestamp(0)) == when
    assert next_run(schedule, when, LONDON, Timestamp(0)) is None


def test_sched_3_a_time_later_today_runs_today() -> None:
    schedule = Weekly(frozenset(range(7)), time(9, 0))
    after = at(KOLKATA, 2027, 3, 1, 8, 0)
    assert next_run(schedule, after, KOLKATA, Timestamp(0)) == at(KOLKATA, 2027, 3, 1, 9, 0)


def test_sched_3_wall_clock_runs_use_the_zone() -> None:
    schedule = Weekly(frozenset({0}), time(9, 0))  # Mondays
    after = at(NEW_YORK, 2027, 3, 1, 9, 0)  # a Monday
    assert next_run(schedule, after, NEW_YORK, Timestamp(0)) == at(NEW_YORK, 2027, 3, 8, 9, 0)
    assert next_run(schedule, after, KOLKATA, Timestamp(0)) != at(NEW_YORK, 2027, 3, 8, 9, 0)


@pytest.mark.parametrize("minute", [30, 31])
@pytest.mark.parametrize("zone", [NEW_YORK, LONDON])
def test_sched_4_a_time_skipped_by_spring_forward_runs_at_the_first_minute_that_exists(
    zone: ZoneInfo,
    minute: int,
) -> None:
    day = 14 if zone is NEW_YORK else 28  # the 2027 change days
    schedule = Weekly(frozenset(range(7)), time(1 if zone is LONDON else 2, minute))
    after = at(zone, 2027, 3, day - 1, 12, 0)
    found = next_run(schedule, after, zone, Timestamp(0))
    assert found is not None
    local = datetime.fromtimestamp(found.millis / 1000, zone)
    assert (local.day, local.hour, local.minute) == (day, 3 if zone is NEW_YORK else 2, 0)
    nxt = next_run(schedule, found, zone, Timestamp(0))
    assert nxt is not None
    assert datetime.fromtimestamp(nxt.millis / 1000, zone).day == day + 1


@pytest.mark.parametrize("zone", [NEW_YORK, LONDON])
def test_sched_4_a_time_repeated_by_fall_back_runs_once_at_its_first_occurrence(
    zone: ZoneInfo,
) -> None:
    day = 7 if zone is NEW_YORK else 31  # the 2027 change days
    month = 11 if zone is NEW_YORK else 10
    schedule = Weekly(frozenset(range(7)), time(1, 30))
    after = at(zone, 2027, month, day - 1, 12, 0)
    first = next_run(schedule, after, zone, Timestamp(0))
    assert first is not None
    first_occurrence = datetime(2027, month, day, 1, 30, tzinfo=zone)  # fold=0
    assert first.millis == int(first_occurrence.timestamp()) * 1000
    second = next_run(schedule, first, zone, Timestamp(0))
    assert second is not None
    assert datetime.fromtimestamp(
        second.millis / 1000, zone
    ).date() == first_occurrence.date() + timedelta(days=1)
    assert second.millis - first.millis == 25 * 60 * MINUTE


def test_sched_4_interval_runs_ignore_the_clock_change() -> None:
    anchor = at(NEW_YORK, 2027, 3, 13, 12, 0)
    after = at(NEW_YORK, 2027, 3, 14, 0, 0)
    found = next_run(Interval(24 * 60), after, NEW_YORK, anchor)
    assert found is not None
    assert found.millis - anchor.millis == 24 * 60 * MINUTE


EXTREME_ZONES = st.sampled_from([ZoneInfo("Etc/GMT-14"), ZoneInfo("Etc/GMT+12"), NEW_YORK, UTC])
texts = st.integers(1, 9999).map(lambda y: f"once at {y:04d}-12-31 23:59") | st.sampled_from(
    ["once at 0001-01-01 00:00", "once at 9999-12-31 23:59", "once at 2000-01-01 00:00"]
)


@given(texts, instants, EXTREME_ZONES)
def test_sched_3_a_parsed_schedule_never_makes_next_run_fail(
    text: str, after: Timestamp, zone: tzinfo
) -> None:
    try:
        schedule = parse_schedule(text)
    except ScheduleError:
        return
    result = next_run(schedule, after, zone, Timestamp(0))
    assert result is None or result > after
