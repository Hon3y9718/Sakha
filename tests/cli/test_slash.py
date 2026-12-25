"""Acceptance tests for the slash commands (docs/PLAN.md, CHT 6 to 8)."""

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.slash import (
    COMMANDS,
    complete,
    complete_with_skills,
    help_text,
    is_known,
    parse,
    parse_skill_call,
    unknown_notice,
)
from agentos.core.config import SKILL_NAME_PATTERN

NAMES = [
    "help",
    "exit",
    "quit",
    "clear",
    "status",
    "keys",
    "audit",
    "tasks",
    "logs",
    "model",
    "skills",
    "folders",
    "agents",
    "orders",
    "connectors",
]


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
        ("/s", ["status", "skills"]),
        ("/S", ["status", "skills"]),
        ("/e", ["exit"]),
        ("/qu", ["quit"]),
        ("/a", ["audit", "agents"]),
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


# CHAT 9: skills in the menu and skill commands


def test_chat_9_the_menu_lists_skills_after_the_built_ins_with_description_and_hint() -> None:
    skills = [("report", "Writes the weekly report.", "[topic]"), ("audit-log", "Reads it.", "")]
    listed = complete_with_skills("/", skills)
    assert [name for name, _ in listed] == [*NAMES, "report", "audit-log"]
    by_name = dict(listed)
    assert "Writes the weekly report." in by_name["report"]
    assert "[topic]" in by_name["report"]
    assert "Reads it." in by_name["audit-log"]


def test_chat_9_a_built_in_always_wins_a_name_clash_in_the_menu() -> None:
    listed = complete_with_skills("/st", [("status", "mine", "")])
    assert listed == complete("/st")


def test_chat_9_typing_part_of_a_skill_name_narrows_the_menu() -> None:
    skills = [("report", "d", ""), ("my-report-2", "d", "")]
    assert [n for n, _ in complete_with_skills("/my-", skills)] == ["my-report-2"]
    assert [n for n, _ in complete_with_skills("/MY-r", skills)] == ["my-report-2"]
    assert complete_with_skills("/report now", skills) == []
    assert complete_with_skills("report", skills) == []


def test_chat_9_a_skill_call_is_a_name_and_a_prompt() -> None:
    assert parse_skill_call("/report this week's mail") == ("report", "this week's mail")
    assert parse_skill_call("/my-report-2   spaced  out ") == ("my-report-2", "spaced  out")
    assert parse_skill_call("/report") == ("report", "")
    assert parse_skill_call("/report\nline two") == ("report", "line two")


@pytest.mark.parametrize("text", ["report", "/", "/ report", "/-a x", "/a- x", "/a--b x", "/a/b x"])
def test_chat_9_other_text_is_not_a_skill_call(text: str) -> None:
    assert parse_skill_call(text) is None


@given(st.text(max_size=40))
def test_chat_9_a_skill_call_always_has_a_valid_skill_name(text: str) -> None:
    called = parse_skill_call(text)
    if called is not None:
        assert re.fullmatch(SKILL_NAME_PATTERN, called[0])


def test_chat_9_slash_parse_still_ignores_names_with_digits_or_hyphens() -> None:
    assert parse("/my-report x") is None
    assert parse("/report2 x") is None
