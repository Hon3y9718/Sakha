"""Acceptance tests for the /status text (docs/PLAN.md, CHT 12)."""

import unicodedata
from functools import partial

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.status import status_lines

HIDING = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
ANY = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=120)


def hides(text: str) -> bool:
    return any(
        unicodedata.category(char) in HIDING or (unicodedata.category(char) == "Zs" and char != " ")
        for char in text
    )


def test_cht_12_the_status_shows_the_facts_and_where_the_key_came_from() -> None:
    lines = status_lines(
        model="openai:gpt-test",
        mode="production",
        folders=["~/work", "/data"],
        tools=["read_file", "shell"],
        tasks_run=3,
        key_source="keychain",
    )
    text = "\n".join(lines)
    for fact in (
        "openai:gpt-test",
        "production",
        "~/work",
        "/data",
        "read_file",
        "shell",
        "3",
        "keychain",
    ):
        assert fact in text


def test_cht_12_with_no_folder_no_tool_and_no_key_the_status_says_so() -> None:
    text = "\n".join(
        status_lines(
            model="ollama:llama3",
            mode="development",
            folders=[],
            tools=[],
            tasks_run=0,
            key_source=None,
        )
    )
    assert "no folder" in text.lower()
    assert "no tools" in text.lower()
    assert "no key needed" in text.lower()


@given(ANY)
def test_cht_12_a_folder_name_cannot_hide_anything_in_the_status(name: str) -> None:
    lines = status_lines(
        model="m", mode="production", folders=[name], tools=[name], tasks_run=0, key_source=None
    )
    assert all(not hides(line) and "\n" not in line for line in lines)


def test_code_9_the_status_lists_the_notes_that_were_loaded_or_says_there_are_none() -> None:
    def status(notes: list[str]) -> str:
        return "\n".join(
            status_lines(
                model="m",
                mode="production",
                folders=[],
                tools=[],
                tasks_run=0,
                key_source=None,
                notes=notes,
            )
        )

    assert "Notes:" in status(["/a/AGENTOS.md", "/b/AGENTOS.md"])
    assert "/a/AGENTOS.md, /b/AGENTOS.md" in status(["/a/AGENTOS.md", "/b/AGENTOS.md"])
    assert "none" in status([]).split("Notes:")[1]


@given(ANY)
def test_code_9_a_notes_path_cannot_hide_anything_in_the_status(name: str) -> None:
    lines = status_lines(
        model="m",
        mode="production",
        folders=[],
        tools=[],
        tasks_run=0,
        key_source=None,
        notes=[name],
    )
    assert all(not hides(line) and "\n" not in line for line in lines)


def test_ask_12_the_status_says_how_many_shell_commands_are_trusted() -> None:
    status = partial(
        status_lines,
        model="m",
        mode="production",
        folders=[],
        tools=[],
        tasks_run=0,
        key_source=None,
    )
    assert "Trusted: 3 shell commands" in "\n".join(status(trusted=3))
    assert "Trusted: 1 shell command" in "\n".join(status(trusted=1))
    assert "Trusted: 1 shell commands" not in "\n".join(status(trusted=1))
    assert "Trusted: none" in "\n".join(status())
