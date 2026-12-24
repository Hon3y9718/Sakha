"""Acceptance tests for prices, the cost of a call and the daily spend limit (SRV 20, 21)."""

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import Price
from agentos.core.models import ModelSpec, Usage
from agentos.core.pricing import SpendMeter, cost_of
from agentos.core.time import Timestamp
from tests.support.clock import FixedClock

DAY_MS = 86_400_000
DAY0 = 20_000 * DAY_MS  # midnight UTC of some day
MODEL = ModelSpec.parse("openai:gpt-4.1-mini")
OTHER = ModelSpec.parse("ollama:llama3:8b")
PRICES = {MODEL: Price(input=Decimal("2"), output=Decimal("10"))}
ONE_CALL = Usage(100_000, 50_000)  # costs 0.20 + 0.50 = 0.70

prices_st = st.decimals(min_value=0, max_value=1000, places=4)
tokens_st = st.integers(min_value=0, max_value=10_000_000)


def meter(
    limit: str = "1.00", spent: str = "0", at: int = DAY0 + 1000
) -> tuple[SpendMeter, FixedClock]:
    clock = FixedClock(Timestamp(at))
    return SpendMeter(PRICES, Decimal(limit), clock, Decimal(spent)), clock


# SRV 20


def test_srv_20_cost_is_dollars_per_million_tokens_for_input_and_output() -> None:
    assert cost_of(PRICES, MODEL, ONE_CALL) == Decimal("0.70")


def test_srv_20_a_model_with_no_price_has_unknown_cost() -> None:
    assert cost_of(PRICES, OTHER, ONE_CALL) is None


@given(prices_st, prices_st, tokens_st, tokens_st, st.integers(min_value=0, max_value=50))
def test_srv_20_cost_is_never_negative_and_grows_in_step_with_the_tokens(
    price_in: Decimal, price_out: Decimal, tokens_in: int, tokens_out: int, times: int
) -> None:
    prices = {MODEL: Price(input=price_in, output=price_out)}
    one = cost_of(prices, MODEL, Usage(tokens_in, tokens_out))
    many = cost_of(prices, MODEL, Usage(tokens_in * times, tokens_out * times))
    assert one is not None
    assert many is not None
    assert one >= 0
    assert many == one * times


@given(prices_st, prices_st)
def test_srv_20_no_tokens_cost_nothing(price_in: Decimal, price_out: Decimal) -> None:
    prices = {MODEL: Price(input=price_in, output=price_out)}
    assert cost_of(prices, MODEL, Usage(0, 0)) == 0


# SRV 21


def test_srv_21_calls_are_allowed_until_todays_spend_reaches_the_limit() -> None:
    spend, _ = meter(limit="1.00")
    assert spend.check(MODEL) is None
    assert spend.record(MODEL, ONE_CALL) == Decimal("0.70")
    assert spend.check(MODEL) is None  # 0.70 spent, below the limit
    spend.record(MODEL, ONE_CALL)
    reason = spend.check(MODEL)
    assert reason is not None
    assert "spend limit" in reason
    assert "$1.00" in reason
    assert spend.limit_reached


def test_srv_21_spend_exactly_at_the_limit_stops_the_next_call() -> None:
    spend, _ = meter(limit="0.70", spent="0.70")
    assert spend.check(MODEL) is not None


def test_srv_21_spend_below_the_limit_by_a_cent_still_allows_a_call() -> None:
    spend, _ = meter(limit="0.70", spent="0.69")
    assert spend.check(MODEL) is None
    assert not spend.limit_reached


def test_srv_21_a_limit_of_zero_allows_no_calls() -> None:
    spend, _ = meter(limit="0")
    assert spend.check(MODEL) is not None


def test_srv_21_a_model_with_no_price_is_refused_and_the_reason_names_it() -> None:
    spend, _ = meter()
    reason = spend.check(OTHER)
    assert reason is not None
    assert "ollama:llama3:8b" in reason
    assert "no price" in reason


def test_srv_21_a_call_with_no_price_adds_nothing() -> None:
    spend, _ = meter()
    assert spend.record(OTHER, ONE_CALL) is None
    assert spend.spent_today == 0


def test_srv_21_spend_starts_again_at_the_utc_day_boundary() -> None:
    spend, clock = meter(limit="0.50", spent="0.60", at=DAY0 + DAY_MS - 1)
    assert spend.check(MODEL) is not None
    clock.advance(1)
    assert spend.check(MODEL) is None
    assert spend.spent_today == 0
    spend.record(MODEL, ONE_CALL)
    assert spend.spent_today == Decimal("0.70")


def test_srv_21_spend_is_kept_as_the_day_goes_on() -> None:
    spend, clock = meter(limit="5", spent="0.60")
    clock.advance(3_600_000)
    assert spend.spent_today == Decimal("0.60")


def test_srv_21_a_call_that_finishes_after_midnight_counts_toward_the_new_day() -> None:
    spend, clock = meter(limit="5", at=DAY0 + DAY_MS - 1)
    spend.record(MODEL, ONE_CALL)
    clock.advance(1)
    spend.record(MODEL, ONE_CALL)
    assert spend.spent_today == Decimal("0.70")


@given(st.lists(st.tuples(tokens_st, tokens_st), max_size=10), st.decimals(0, 5, places=2))
def test_srv_21_spend_is_the_sum_of_the_costs_added(
    calls: list[tuple[int, int]], start: Decimal
) -> None:
    spend, _ = meter(limit="1000000", spent=str(start))
    total = start
    for tokens_in, tokens_out in calls:
        cost = spend.record(MODEL, Usage(tokens_in, tokens_out))
        assert cost is not None
        total += cost
    assert spend.spent_today == total


# SRV 20: no limit set (the chat): prices and counts, never refuses


def test_srv_20_with_no_limit_every_call_is_allowed_even_without_a_price() -> None:
    spend = SpendMeter(PRICES, None, FixedClock(Timestamp(DAY0)))
    assert spend.check(OTHER) is None
    assert spend.record(MODEL, ONE_CALL) == Decimal("0.70")
    assert spend.record(OTHER, ONE_CALL) is None
    assert spend.check(MODEL) is None
    assert not spend.limit_reached
    assert spend.spent_today == Decimal("0.70")
