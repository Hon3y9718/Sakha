"""Acceptance tests for showing outside text safely (docs/PLAN.md, APR 1-3)."""

import re
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.escape import escape_for_display, strip_hiding

HIDING = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
ESCAPE = re.compile(r"\\\\|\\n|\\r|\\t|\\u\{([0-9A-F]{4,})\}")
SINGLE = {"\\\\": "\\", "\\n": "\n", "\\r": "\r", "\\t": "\t"}


def decode(shown: str) -> str:
    """The reverse of the escaping, so a test can check that nothing was lost."""
    return ESCAPE.sub(
        lambda m: SINGLE[m.group(0)] if m.group(1) is None else chr(int(m.group(1), 16)), shown
    )


# APR 1: what is written out


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("a\\b", "a\\\\b"),
        ("one\ntwo", "one\\ntwo"),
        ("one\r\ntwo", "one\\r\\ntwo"),
        ("a\tb", "a\\tb"),
        ("\x1b[31mred", "\\u{001B}[31mred"),
        ("a\x00b", "a\\u{0000}b"),
        ("a\x7fb", "a\\u{007F}b"),
        ("a\x85b", "a\\u{0085}b"),
        ("a\u202eb", "a\\u{202E}b"),
        ("a\u2066b\u2069", "a\\u{2066}b\\u{2069}"),
        ("a\u200bb\u200cc\u200dd\ufeffe", "a\\u{200B}b\\u{200C}c\\u{200D}d\\u{FEFF}e"),
        ("a\u2028b\u2029c", "a\\u{2028}b\\u{2029}c"),
        ("a\u00a0b", "a\\u{00A0}b"),
        ("a\u3000b", "a\\u{3000}b"),
        ("a\ue000b", "a\\u{E000}b"),
        ("a\U000e0041b", "a\\u{E0041}b"),
        ("a\ud800b", "a\\u{D800}b"),
        ("a\u0378b", "a\\u{0378}b"),
    ],
)
def test_apr_1_every_character_that_could_hide_something_is_written_out(
    text: str, shown: str
) -> None:
    assert escape_for_display(text) == shown


@pytest.mark.parametrize(
    "text",
    ["", "ls -la ~/work", "café naïve", "日本語", "emoji \U0001f600", "a b  c", "[red]x[/red]"],
)
def test_apr_1_ordinary_text_is_left_alone(text: str) -> None:
    assert escape_for_display(text) == text


# APR 2: nothing hides, and nothing is lost

ANY_TEXT = st.text(alphabet=st.characters(blacklist_categories=()), max_size=200)


@given(ANY_TEXT)
def test_apr_2_the_output_has_no_hiding_character_and_decodes_back_to_the_input(text: str) -> None:
    shown = escape_for_display(text)
    for char in shown:
        category = unicodedata.category(char)
        assert category not in HIDING
        assert category != "Zs" or char == " "
    assert decode(shown) == text


@given(ANY_TEXT, ANY_TEXT)
def test_apr_2_two_different_texts_never_look_the_same(first: str, second: str) -> None:
    if first != second:
        assert escape_for_display(first) != escape_for_display(second)


# APR 3: the cases that matter most


def test_apr_3_a_second_command_after_a_newline_stays_on_the_same_visible_line() -> None:
    shown = escape_for_display("ls\nrm -rf ~")
    assert shown == "ls\\nrm -rf ~"
    assert "\n" not in shown


def test_apr_3_trojan_source_shows_its_direction_switches() -> None:
    shown = escape_for_display('echo "safe\u202efr- mr\u2066" ; rm -rf ~')
    assert "\\u{202E}" in shown
    assert "\\u{2066}" in shown
    assert "\u202e" not in shown


def test_apr_3_a_typed_backslash_n_does_not_look_like_a_newline() -> None:
    assert escape_for_display("a\\nb") == "a\\\\nb"
    assert escape_for_display("a\\nb") != escape_for_display("a\nb")


# STA 13: printing to a terminal, line breaks kept


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("one\ntwo\tthree", "one\ntwo\tthree"),
        ("a\\b", "a\\b"),
        ("a\rb", "a\\rb"),
        ("\x1b[31mred", "\\u{001B}[31mred"),
        ("a" + chr(0x202E) + "b", "a\\u{202E}b"),
        ("a" + chr(0x00A0) + "b", "a\\u{00A0}b"),
    ],
)
def test_sta_13_with_the_layout_kept_only_the_hiding_characters_are_written_out(
    text: str, shown: str
) -> None:
    assert escape_for_display(text, keep_layout=True) == shown


@given(ANY_TEXT)
def test_sta_13_with_the_layout_kept_nothing_but_line_breaks_and_tabs_can_hide(text: str) -> None:
    for char in escape_for_display(text, keep_layout=True):
        if char not in "\n\t":
            assert unicodedata.category(char) not in HIDING
            assert unicodedata.category(char) != "Zs" or char == " "


def test_sta_13_by_default_the_line_breaks_are_still_written_out() -> None:
    assert escape_for_display("a\nb") == "a\\nb"


# APP 17: what you type is cleaned of hiding characters


@pytest.mark.parametrize(
    ("text", "clean", "count"),
    [
        ("plain text", "plain text", 0),
        ("two\nlines\tand a tab", "two\nlines\tand a tab", 0),
        ("caf\u00e9 \u65e5\u672c \U0001f600", "caf\u00e9 \u65e5\u672c \U0001f600", 0),
        ("a\x1b[31mb", "a[31mb", 1),
        ("a" + chr(0x202E) + "b" + chr(0x200B) + "c", "abc", 2),
        ("windows\r\nline", "windows\nline", 1),
        ("a" + chr(0xE000) + chr(0x0378) + "b", "ab", 2),
        ("a" + chr(0x00A0) + "b" + chr(0x2003) + "c", "a b c", 2),
        ("\\ backslash stays", "\\ backslash stays", 0),
    ],
)
def test_app_17_only_hiding_characters_are_removed_and_counted(
    text: str, clean: str, count: int
) -> None:
    assert strip_hiding(text) == (clean, count)


@given(ANY_TEXT)
def test_app_17_what_comes_out_hides_nothing_and_clean_text_is_unchanged(text: str) -> None:
    clean, count = strip_hiding(text)
    for char in clean:
        assert char in "\n\t" or unicodedata.category(char) not in HIDING
        assert unicodedata.category(char) != "Zs" or char == " "
    assert strip_hiding(clean) == (clean, 0)
    assert (count == 0) == (clean == text)
