"""Acceptance tests for secrets and redaction (docs/PLAN.md, SEC 3-8)."""

import copy
import json
import logging
import urllib.parse

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonValue
from agentos.core.secrets import REDACTED, Redactor, Secret, SecretError, StreamRedactor

VALUE = "sk-live-7f3a9c0d1e2b4a56"
OTHER = "tok-other-98d7c6b5a4f30211"

HEX_TAILS = st.text(alphabet="0123456789abcdef", min_size=7, max_size=20)
# Letters that never occur in a hex tail or in FILLER, so secrets cannot overlap by accident.
FILLER = st.text(alphabet="jklmnopqrstuvwxyz -_.:/\n", max_size=20)


# SEC 3


@given(HEX_TAILS)
def test_sec_3_a_secret_never_shows_its_value(tail: str) -> None:
    value = "K" + tail
    secret = Secret(value)
    shown = [repr(secret), str(secret), f"{secret}", f"{secret!r}", "%s" % secret]  # noqa: UP031
    assert all(value not in text and REDACTED in text for text in shown)


def test_sec_3_a_logged_secret_stays_hidden(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        logging.getLogger("agentos.test").warning("using key %s", Secret(VALUE))
    assert VALUE not in caplog.text
    assert REDACTED in caplog.text


# SEC 5

PRINTABLE = st.characters(categories=["L", "N", "P", "S"]) | st.just(" ")


@given(st.text(PRINTABLE, min_size=8, max_size=40).filter(lambda v: v == v.strip()))
def test_sec_5_a_usable_value_is_kept_exactly(value: str) -> None:
    assert Secret(value).reveal() == value


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("secret7", "at least 8"),
        (" leading-space-key-1234", "whitespace"),
        ("trailing-newline-key-1234\n", "whitespace"),
        ("nul" + chr(0) + "inside-key-123456", "non-printable"),
        ("zero" + chr(0x200B) + "width-key-123456", "non-printable"),
    ],
)
def test_sec_5_unusable_values_are_rejected_without_echoing_them(value: str, reason: str) -> None:
    with pytest.raises(SecretError) as caught:
        Secret(value)
    assert reason in str(caught.value)
    assert value not in str(caught.value)


# SEC 4


@given(
    st.lists(HEX_TAILS, max_size=3, unique=True),
    st.lists(st.tuples(FILLER, st.integers(-1, 2)), max_size=6),
)
def test_sec_4_every_secret_is_replaced_and_nothing_else_changes(
    tails: list[str], parts: list[tuple[str, int]]
) -> None:
    values = [chr(ord("G") + i) + tail for i, tail in enumerate(tails)]
    text = expected = ""
    for filler, pick in parts:
        value = values[pick % len(values)] if values and pick >= 0 else None
        text += filler + (value or "")
        expected += filler + (REDACTED if value else "")
    redactor = Redactor([Secret(v) for v in values])
    assert redactor.redact(text) == expected
    assert redactor.redact(expected) == expected


# SEC 6


def test_sec_6_the_longest_secret_wins_so_no_fragment_is_left() -> None:
    # Both secrets start at the same place, so the longer one must be tried first.
    short, long = Secret("abcdefgh"), Secret("abcdefgh12345678")
    for secrets in ([short, long], [long, short]):
        text = "x abcdefgh12345678 y abcdefgh z"
        assert Redactor(secrets).redact(text) == "x [REDACTED] y [REDACTED] z"


# SEC 7


def spellings(value: str) -> list[str]:
    return [
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        urllib.parse.quote(value, safe=""),
        urllib.parse.quote_plus(value),
    ]


@given(
    st.text(alphabet='abcXYZ019+/=" \\%-_é€', min_size=8, max_size=24).filter(
        lambda v: v == v.strip()
    )
)
def test_sec_7_json_and_url_spellings_are_replaced_too(value: str) -> None:
    redactor = Redactor([Secret(value)])
    assert all(redactor.redact(f"<{form}>") == "<[REDACTED]>" for form in spellings(value))


# SEC 8


def test_sec_8_redact_json_cleans_a_copy_of_every_string_and_key() -> None:
    tree: JsonValue = {
        "a": [VALUE, 1, 2.5, True, None, {"deep": f"x {VALUE} y", "n": [OTHER]}],
        VALUE: "the key holds the secret",
        "ok": "nothing here",
    }
    before = copy.deepcopy(tree)
    out = Redactor([Secret(VALUE), Secret(OTHER)]).redact_json(tree)
    assert tree == before
    assert out == {
        "a": ["[REDACTED]", 1, 2.5, True, None, {"deep": "x [REDACTED] y", "n": ["[REDACTED]"]}],
        "[REDACTED]": "the key holds the secret",
        "ok": "nothing here",
    }
    assert isinstance(out, dict)
    assert out["a"][3] is True  # type: ignore[index]


# STR 1 and 2: text that arrives in pieces


def forms(value: str) -> list[str]:
    """Every way a secret can be written: as it is, then the other spellings."""
    return [value, *spellings(value)]


def stream(redactor: Redactor, pieces: list[str]) -> list[str]:
    """What a `StreamRedactor` gives out for each piece, and then for the end."""
    streamer = StreamRedactor(redactor)
    return [*(streamer.feed(piece) for piece in pieces), streamer.finish()]


def test_str_1_with_no_secret_nothing_is_kept_back_and_every_piece_comes_straight_out() -> None:
    redactor = Redactor([])
    assert redactor.hold == 0
    assert stream(redactor, ["one ", "", "two"]) == ["one ", "", "two", ""]


@given(HEX_TAILS)
def test_str_1_the_hold_is_one_less_than_the_longest_spelling(tail: str) -> None:
    value = 'K"' + tail + "\u00e9/ z"
    assert Redactor([Secret(value)]).hold == max(len(form) for form in forms(value)) - 1


def test_str_1_a_secret_in_one_piece_is_replaced_and_the_end_is_given_out_at_the_finish() -> None:
    redactor = Redactor([Secret(VALUE)])
    given_out = stream(redactor, [f"before {VALUE} after"])
    assert "".join(given_out) == f"before {REDACTED} after"
    assert given_out[0] != "".join(given_out)  # the end was kept back until the finish
    assert VALUE not in "".join(given_out)


def test_str_1_finishing_twice_gives_nothing_the_second_time() -> None:
    streamer = StreamRedactor(Redactor([Secret(VALUE)]))
    streamer.feed("some text")
    assert streamer.finish()
    assert streamer.finish() == ""


def test_str_1_a_stream_that_is_dropped_without_finishing_never_shows_the_kept_back_end() -> None:
    redactor = Redactor([Secret(VALUE)])
    streamer = StreamRedactor(redactor)
    shown = streamer.feed("the key starts " + VALUE[:10])
    assert VALUE[:10] not in shown
    assert VALUE[:4] not in shown


def test_str_2_a_secret_cut_at_every_position_into_two_pieces_is_never_shown() -> None:
    redactor = Redactor([Secret(VALUE)])
    text = f"The key is {VALUE}, keep it safe."
    for cut in range(len(text) + 1):
        given_out = stream(redactor, [text[:cut], text[cut:]])
        for so_far in range(1, len(given_out) + 1):
            assert VALUE not in "".join(given_out[:so_far]), cut
        assert "".join(given_out) == redactor.redact(text), cut


def test_str_2_a_secret_cut_at_every_pair_of_positions_into_three_pieces_is_never_shown() -> None:
    redactor = Redactor([Secret(VALUE)])
    text = f"a {VALUE} b"
    for first in range(len(text) + 1):
        for second in range(first, len(text) + 1):
            pieces = [text[:first], text[first:second], text[second:]]
            given_out = "".join(stream(redactor, pieces))
            assert given_out == redactor.redact(text), (first, second)


def test_str_2_the_json_and_url_spellings_are_held_back_for_as_long_as_they_are() -> None:
    value = 'K"q/\u00e9 x+y=z-9f3a'
    redactor = Redactor([Secret(value)])
    for form in forms(value):
        text = f"say {form} now"
        for cut in range(len(text) + 1):
            given_out = "".join(stream(redactor, [text[:cut], text[cut:]]))
            assert given_out == redactor.redact(text), (form, cut)
            assert form not in given_out


def test_str_2_empty_pieces_and_a_secret_at_the_very_start_or_end_are_handled() -> None:
    redactor = Redactor([Secret(VALUE)])
    for text in (VALUE, VALUE + "tail", "head" + VALUE, VALUE + VALUE):
        for pieces in (["", text, ""], [text[:5], "", text[5:]], list(text)):
            assert "".join(stream(redactor, pieces)) == redactor.redact(text)


def test_str_2_text_that_is_only_part_of_a_secret_is_shown_in_full_at_the_finish() -> None:
    redactor = Redactor([Secret(VALUE)])
    assert "".join(stream(redactor, [VALUE[:8]])) == VALUE[:8]


@given(
    st.lists(st.tuples(FILLER, st.sampled_from([VALUE, OTHER, ""]), st.integers(0, 4)), max_size=6),
    st.lists(st.integers(1, 12), min_size=1, max_size=8),
)
def test_str_2_random_text_with_secrets_cut_into_random_pieces_never_shows_a_secret(
    parts: list[tuple[str, str, int]], sizes: list[int]
) -> None:
    redactor = Redactor([Secret(VALUE), Secret(OTHER)])
    text = ""
    for filler, secret, form in parts:
        text += filler + (forms(secret)[form] if secret else "")
    pieces: list[str] = []
    position = 0
    for size in sizes * (len(text) // max(sum(sizes), 1) + 2):
        if position >= len(text):
            break
        pieces.append(text[position : position + size])
        position += size
    given_out = stream(redactor, pieces)
    for so_far in range(1, len(given_out) + 1):
        shown = "".join(given_out[:so_far])
        assert all(form not in shown for secret in (VALUE, OTHER) for form in forms(secret))
    assert "".join(given_out) == redactor.redact(text)


@given(st.lists(st.text(max_size=12), max_size=6))
def test_str_2_what_is_kept_back_never_exceeds_the_hold(pieces: list[str]) -> None:
    redactor = Redactor([Secret(VALUE)])
    streamer = StreamRedactor(redactor)
    seen = ""
    emitted = ""
    for piece in pieces:
        seen += piece
        emitted += streamer.feed(piece)
        assert len(redactor.redact(seen)) - len(emitted) <= redactor.hold


# MODEL 10


def test_model_10_a_secret_added_later_is_hidden_and_the_earlier_ones_still_are() -> None:
    redactor = Redactor([Secret("sk-first-0123456789abcdef")])
    redactor.add(Secret("sk-second-0123456789abcdef"))
    text = "a sk-first-0123456789abcdef b sk-second-0123456789abcdef c"
    assert redactor.redact(text) == f"a {REDACTED} b {REDACTED} c"


def test_model_10_a_secret_added_later_is_held_back_in_a_stream_too() -> None:
    redactor = Redactor([])
    redactor.add(Secret("sk-late-0123456789abcdef"))
    stream = StreamRedactor(redactor)
    shown = stream.feed("see sk-late-0123") + stream.feed("456789abcdef now") + stream.finish()
    assert shown == f"see {REDACTED} now"
