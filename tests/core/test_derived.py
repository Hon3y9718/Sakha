"""Acceptance tests for the time to live of data derived from Google (docs/PLAN.md, GMCP 7)."""

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.derived import DERIVED_TTL_MILLIS, expires_at, is_expired
from agentos.core.time import Timestamp

DAY = 24 * 60 * 60 * 1000


def test_gmcp_7_the_time_to_live_is_thirty_days() -> None:
    assert DERIVED_TTL_MILLIS == 30 * DAY


@given(marked=st.integers(min_value=0, max_value=10**13), later=st.integers(0, 10**11))
def test_gmcp_7_a_row_expires_exactly_thirty_days_after_it_was_marked(
    marked: int, later: int
) -> None:
    expiry = expires_at(Timestamp(marked))
    assert expiry.millis == marked + 30 * DAY
    assert is_expired(expiry, Timestamp(marked + later)) == (later >= 30 * DAY)
