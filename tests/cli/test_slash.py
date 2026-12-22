"""Acceptance tests for the slash commands (docs/PLAN.md, CHT 6 to 8)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.slash import COMMANDS, complete, help_text, is_known, parse, unknown_notice

NAMES = ["help", "exit", "quit", "clear", "status", "keys", "audit", "tasks", "logs", "model"]


def test_cht_6_the_commands_are_these_each_with_a_description() -> None:
    assert [name for name, _ in COMMANDS] == NAMES
    assert all(description.strip() and "\n" not in description for _, description in COMMANDS)
    assert all(is_known(name) for name in NAMES)
    assert not is_known("nope")
    assert not is_known("HELP")  # parse() lowers the case before asking


def test_cht_6_a_slash_alone_lists_every_command_in_order() -> None:
    assert [name for name, _ in complete("/")] == NAMES


@pytest.mark.parametrize(
    ("typed", "names"),
    [
        ("/s", ["status"]),
        ("/S", ["status"]),
        ("/e", ["exit"]),
        ("/qu", ["quit"]),
        ("/a", ["audit"]),
        ("/model", ["model"]),
        ("/modelx", []),
        ("/zzz", []),
    ],
)
def test_cht_6_typing_part_of_a_name_lists_the_commands_that_start_with_it(
    typed: str, names: list[str]
) -> None:
    assert [name for name, _ in complete(typed)] == names


@pytest.mark.parametrize(
    "typed", ["", "s", "/status now", "/ status", "/status ", "//", "/s/t", "/1"]
)
def test_cht_6_anything_else_lists_nothing(typed: str) -> None:
    assert complete(typed) == []


def test_cht_7_a_command_is_its_name_and_its_arguments() -> None:
    assert parse("/audit abc-123") == ("audit", "abc-123")
    assert parse("/audit    spaced   out  ") == ("audit", "spaced   out")
    assert parse("/tasks") == ("tasks", "")
    assert parse("/AUDIT x") == ("audit", "x")
    assert parse("/clear\nmore") == ("clear", "more")
    assert parse("/nonsense here") == ("nonsense", "here")


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        "",
        "/",
        "/ audit",
        "/etc/passwd what is it",
        "/Users/me/file.txt",
        "//audit",
        "/audit2",
        "/é",
        " /audit",
    ],
)
def test_cht_7_a_message_that_only_starts_with_a_slash_is_a_normal_message(text: str) -> None:
    assert parse(text) is None


@given(st.text(max_size=40))
def test_cht_7_no_text_ever_makes_a_command_with_a_bad_name(text: str) -> None:
    parsed = parse(text)
    if parsed is not None:
        name, arguments = parsed
        assert name.isascii()
        assert name.isalpha()
        assert name == name.lower()
        assert arguments == arguments.strip()


def test_cht_8_an_unknown_command_is_named_and_the_known_ones_are_listed() -> None:
    notice = unknown_notice("frobnicate")
    assert "/frobnicate" in notice
    for name in NAMES:
        assert f"/{name}" in notice


def test_cht_8_the_help_lists_every_command_the_keys_and_the_warning_about_keys() -> None:
    lines = help_text()
    text = "\n".join(lines)
    for name, description in COMMANDS:
        assert any(line.lstrip().startswith(f"/{name}") and description in line for line in lines)
    for key in ("Enter", "Esc", "Ctrl+C", "Ctrl+D"):
        assert key in text
    assert "API key" in text
    assert "paste" in text.lower()
