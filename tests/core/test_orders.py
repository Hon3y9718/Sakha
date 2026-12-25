"""Acceptance tests for standing orders (docs/PLAN.md, SCHED 5)."""

import unicodedata
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.ids import UserId
from agentos.core.orders import OrderError, StandingOrder
from agentos.core.schedule import parse_schedule
from agentos.core.task import MAX_INPUT_BYTES
from agentos.core.time import Timestamp
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000
USER = UserId("alice")
CLOCK = FixedClock(Timestamp(T0))


def make(
    name: str = "morning",
    text: str = "list today's calendar",
    schedule: str = "every day at 8:30",
    zone: str = "Europe/Berlin",
) -> StandingOrder:
    return StandingOrder.new(USER, name, text, schedule, zone, CLOCK)


def test_sched_5_a_new_order_has_a_v7_id_is_enabled_and_keeps_its_fields() -> None:
    order = make()
    assert isinstance(order.id, UUID)
    assert order.id.version == 7
    assert make().id != order.id
    assert order.enabled
    assert order.created_at == Timestamp(T0)
    assert (order.user, order.name, order.text, order.zone) == (
        USER,
        "morning",
        "list today's calendar",
        "Europe/Berlin",
    )


def test_sched_5_the_schedule_is_kept_as_its_canonical_text() -> None:
    order = make(schedule="Every  Monday, friday at 8:05")
    assert order.schedule == str(parse_schedule("every Monday, friday at 8:05"))
    assert parse_schedule(order.schedule) == parse_schedule("every monday, friday at 08:05")


@pytest.mark.parametrize("name", ["a", "x" * 40, "daily summary", "r\u00e9sum\u00e9 \u65e5\u672c"])
def test_sched_5_names_of_one_to_forty_printable_characters_are_accepted(name: str) -> None:
    assert make(name=name).name == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "x" * 41,
        " lead",
        "trail ",
        "a\nb",
        "a\x00b",
        "a\u202eb",
        "a\u200bb",
        "a\u00a0b",
        "a\u2028b",
    ],
)
def test_sched_5_a_bad_name_is_refused_naming_the_field(name: str) -> None:
    with pytest.raises(OrderError, match="name") as info:
        make(name=name)
    assert all(unicodedata.category(c)[0] != "C" for c in str(info.value))
    assert "\u00a0" not in str(info.value)


@given(st.text(max_size=60))
def test_sched_5_any_name_is_accepted_only_if_plain_and_short_and_never_echoed_hidden(
    name: str,
) -> None:
    plain = (
        1 <= len(name) <= 40
        and name == name.strip()
        and name.isprintable()
        and not any(unicodedata.category(c) in {"Cf", "Zl", "Zp"} for c in name)
    )
    if plain:
        assert make(name=name).name == name
    else:
        with pytest.raises(OrderError) as info:
            make(name=name)
        assert str(info.value).isprintable()


@pytest.mark.parametrize("text", ["", "  \n", "x" * (MAX_INPUT_BYTES + 1), "\ud800"])
def test_sched_5_text_follows_the_task_input_rules(text: str) -> None:
    with pytest.raises(OrderError, match="text"):
        make(text=text)


def test_sched_5_text_of_the_largest_allowed_size_is_accepted() -> None:
    assert make(text="x" * MAX_INPUT_BYTES).text == "x" * MAX_INPUT_BYTES


@pytest.mark.parametrize("schedule", ["", "sometimes", "every day at 25:00", "every 1 minutes"])
def test_sched_5_a_schedule_that_does_not_parse_is_refused_naming_the_field(schedule: str) -> None:
    with pytest.raises(OrderError, match="schedule"):
        make(schedule=schedule)


@pytest.mark.parametrize(
    "zone", ["UTC", "Europe/Berlin", "America/Argentina/Buenos_Aires", "Etc/GMT+5"]
)
def test_sched_5_an_iana_style_zone_name_is_accepted(zone: str) -> None:
    assert make(zone=zone).zone == zone


@pytest.mark.parametrize(
    "zone", ["", " UTC", "Europe/Berlin\n", "../etc/passwd", "a//b", "/UTC", "x" * 65, "Zone\u202e"]
)
def test_sched_5_a_zone_that_is_not_shaped_like_a_zone_name_is_refused(zone: str) -> None:
    with pytest.raises(OrderError, match="zone") as info:
        make(zone=zone)
    assert str(info.value).isprintable()
