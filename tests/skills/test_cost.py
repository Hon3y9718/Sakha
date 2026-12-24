"""Acceptance tests for the skill token estimates (docs/PLAN.md, CHAT 10)."""

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.skills.cost import (
    catalogue_tokens,
    estimate_tokens,
    loaded_tokens,
    too_many_enabled,
)
from agentos.skills.skill import Skill


def skill(**changes: object) -> Skill:
    base = Skill("ab", "x" * 10, None, None, (), False, True, None, (), (), "y" * 9, False)
    return dataclasses.replace(base, **changes)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    ("text", "tokens"), [("", 0), ("a", 1), ("abcd", 1), ("abcde", 2), ("a" * 400, 100)]
)
def test_chat_10_a_token_is_four_characters_rounded_up(text: str, tokens: int) -> None:
    assert estimate_tokens(text) == tokens


@given(st.text(min_size=1, max_size=200))
def test_chat_10_the_estimate_is_the_smallest_whole_number_covering_a_quarter_of_the_length(
    text: str,
) -> None:
    tokens = estimate_tokens(text)
    assert 4 * (tokens - 1) < len(text) <= 4 * tokens


def test_chat_10_the_catalogue_cost_counts_the_name_and_the_description_cut_short() -> None:
    assert catalogue_tokens(skill(), 4) == 2  # "ab" + 4 characters
    assert catalogue_tokens(skill(), 50) == 3  # "ab" + the whole 10 characters
    assert catalogue_tokens(skill(description="x"), 50) == 1


def test_chat_10_the_loaded_cost_counts_the_body_only() -> None:
    assert loaded_tokens(skill()) == 3
    assert loaded_tokens(skill(body="")) == 0


def test_chat_10_the_warning_appears_only_above_the_limit_and_says_it_is_an_estimate() -> None:
    assert too_many_enabled([4, 5], 2) is None
    assert too_many_enabled([], 1) is None
    assert too_many_enabled([4, 5, 6], 2) == (
        "3 skills enabled, about 15 tokens on every request (estimate). /skills to trim."
    )
