"""Acceptance tests for secrets and redaction (docs/PLAN.md, SEC 3-8)."""

import copy
import json
import logging
import urllib.parse

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonValue
from agentos.core.secrets import REDACTED, Redactor, Secret, SecretError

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
