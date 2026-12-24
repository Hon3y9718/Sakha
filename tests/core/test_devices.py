"""Acceptance tests for device names, tokens, codes and the failure limiter (SRV 2-6)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.devices import (
    PAIRING_CODE_TTL_MILLIS,
    DeviceKind,
    DeviceNameError,
    FailureLimiter,
    code_is_valid_at,
    credential_matches,
    device_name,
    hash_credential,
    new_pairing_code,
    new_token,
)
from agentos.core.time import Timestamp
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000
MINUTE = 60_000


# SRV 2, 5: tokens and codes


def test_srv_2_tokens_are_long_random_and_different_each_time() -> None:
    tokens = {new_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(t) >= 43 for t in tokens)  # 256 bits in url-safe text


def test_srv_2_pairing_codes_are_short_unambiguous_and_different() -> None:
    codes = {new_pairing_code() for _ in range(200)}
    assert len(codes) == 200
    for code in codes:
        assert len(code) == 8
        assert not set(code) & set("01OIL")
        assert code == code.upper()


@given(st.text(max_size=80), st.text(max_size=80))
def test_srv_2_a_right_secret_matches_and_a_wrong_one_never_does(a: str, b: str) -> None:
    stored = hash_credential(a)
    assert credential_matches(stored, a)
    assert credential_matches(stored, b) == (a == b)


def test_srv_5_the_hash_does_not_contain_the_secret() -> None:
    token = new_token()
    assert token not in hash_credential(token)


@given(st.integers(min_value=0, max_value=2 * PAIRING_CODE_TTL_MILLIS))
def test_srv_2_a_code_is_valid_for_exactly_ten_minutes(age: int) -> None:
    assert code_is_valid_at(Timestamp(T0), Timestamp(T0 + age)) == (age < 10 * MINUTE)


# SRV 6: names


@given(
    st.text(alphabet=st.characters(codec="utf-8", categories=["L", "N"]), min_size=1, max_size=64)
)
def test_srv_6_ordinary_names_are_accepted_unchanged(name: str) -> None:
    assert device_name(name) == name


def test_srv_6_a_name_with_spaces_inside_is_accepted() -> None:
    assert device_name("Umesh's MacBook") == "Umesh's MacBook"


@pytest.mark.parametrize(
    "bad",
    ["", "x" * 65, " lead", "trail ", "a\nb", "a\x1b[31mb", "a\u202eb", "a\u200bb", "a\u00a0b"],
)
def test_srv_6_names_with_hidden_characters_or_wrong_size_are_refused(bad: str) -> None:
    with pytest.raises(DeviceNameError):
        device_name(bad)


def test_srv_6_a_name_of_64_characters_is_accepted() -> None:
    assert device_name("x" * 64) == "x" * 64


def test_srv_2_kinds_are_device_and_client() -> None:
    assert {k.value for k in DeviceKind} == {"device", "client"}


# SRV 5: failure limiter


def test_srv_5_a_first_failure_is_not_slowed() -> None:
    limiter = FailureLimiter(FixedClock(Timestamp(T0)))
    assert limiter.check("1.2.3.4").delay_millis == 0
    assert limiter.record_failure("1.2.3.4").delay_millis == 0


def test_srv_5_repeated_failures_are_slowed_more_each_time() -> None:
    limiter = FailureLimiter(FixedClock(Timestamp(T0)))
    delays = [limiter.record_failure("a").delay_millis for _ in range(9)]
    assert delays == sorted(delays)
    assert delays[-1] > delays[2] > 0


def test_srv_5_ten_failures_in_ten_minutes_refuse_the_address_for_fifteen() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for _ in range(9):
        assert not limiter.record_failure("a").refused
    assert limiter.record_failure("a").refused
    assert limiter.check("a").refused
    assert limiter.check("a").retry_after_millis == 15 * MINUTE
    clock.advance(15 * MINUTE - 1)
    assert limiter.check("a").refused
    clock.advance(1)
    assert not limiter.check("a").refused


def test_srv_5_another_address_is_not_affected() -> None:
    limiter = FailureLimiter(FixedClock(Timestamp(T0)))
    for _ in range(10):
        limiter.record_failure("a")
    assert not limiter.check("b").refused
    assert limiter.check("b").delay_millis == 0


def test_srv_5_failures_spread_over_more_than_ten_minutes_do_not_refuse() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for _ in range(30):
        assert not limiter.record_failure("a").refused
        clock.advance(2 * MINUTE)


def test_srv_5_trying_again_while_refused_does_not_extend_the_wait() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for _ in range(10):
        limiter.record_failure("a")
    clock.advance(10 * MINUTE)
    limiter.record_failure("a")
    assert limiter.check("a").retry_after_millis == 5 * MINUTE


def test_srv_5_many_addresses_do_not_grow_memory_without_bound() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for i in range(5000):
        limiter.record_failure(f"10.0.{i // 256}.{i % 256}")
        clock.advance(MINUTE)
    assert limiter.tracked_addresses() < 1500


def test_srv_2_a_code_is_still_valid_one_millisecond_before_ten_minutes_and_not_at_ten() -> None:
    assert code_is_valid_at(Timestamp(T0), Timestamp(T0 + 10 * MINUTE - 1))
    assert not code_is_valid_at(Timestamp(T0), Timestamp(T0 + 10 * MINUTE))


def test_srv_2_a_token_is_exactly_256_bits() -> None:
    assert len(new_token()) == 43


def test_srv_5_the_delay_doubles_from_the_third_failure_up_to_five_seconds() -> None:
    limiter = FailureLimiter(FixedClock(Timestamp(T0)))
    verdicts = [limiter.record_failure("a") for _ in range(9)]
    assert [v.delay_millis for v in verdicts] == [0, 0, 250, 500, 1000, 2000, 4000, 5000, 5000]
    assert not any(v.refused or v.retry_after_millis for v in verdicts)
    assert limiter.check("a") == verdicts[-1]


def test_srv_5_a_failure_exactly_ten_minutes_old_no_longer_counts() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for _ in range(9):
        limiter.record_failure("a")
    clock.advance(10 * MINUTE)
    assert limiter.check("a").delay_millis == 0
    assert not limiter.record_failure("a").refused


def test_srv_5_failing_while_refused_stays_refused_and_is_not_counted_again() -> None:
    clock = FixedClock(Timestamp(T0))
    limiter = FailureLimiter(clock)
    for _ in range(10):
        limiter.record_failure("a")
    assert limiter.tracked_addresses() == 1
    again = limiter.record_failure("a")
    assert again.refused
    assert again.retry_after_millis == 15 * MINUTE
    limiter.record_failure("b")
    assert limiter.tracked_addresses() == 2


def test_srv_5_cleaning_up_many_addresses_keeps_the_recent_failures_of_the_rest() -> None:
    limiter = FailureLimiter(FixedClock(Timestamp(T0)))
    for _ in range(5):
        limiter.record_failure("keep")
    for i in range(1100):
        limiter.record_failure(f"other-{i}")
    assert limiter.check("keep").delay_millis == 1000
