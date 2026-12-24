"""Acceptance tests for the /status text (docs/PLAN.md, CHT 12)."""

import unicodedata
from functools import partial
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.status import skills_hint, status_lines
from agentos.skills.checks import check
from agentos.skills.library import FoundSkill, find, install, offered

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


# CHAT 10: the hint about skills


def _enabled(tmp_path: Path, count: int) -> list[FoundSkill]:
    home = tmp_path / "home"
    home.mkdir()
    for number in range(count):
        name = f"skill-{number}"
        folder = tmp_path / "src" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Does a job.\n---\nB\n")
        install(home, check(folder), str(folder), None, 1)
    return list(offered(find(home, []), []))


def test_chat_10_no_hint_up_to_warn_above_and_a_labelled_one_above(tmp_path: Path) -> None:
    enabled = _enabled(tmp_path, 3)
    assert skills_hint(enabled, 250, 3) is None
    hint = skills_hint(enabled, 250, 2)
    assert hint is not None
    assert hint.startswith("3 skills enabled, about ")
    assert hint.endswith(" tokens on every request (estimate). /skills to trim.")


def test_chat_10_the_hint_counts_the_catalogue_cost_of_every_enabled_skill(tmp_path: Path) -> None:
    enabled = _enabled(tmp_path, 2)
    each = -(-len("skill-0Does a job.") // 4)
    assert skills_hint(enabled, 250, 1) == (
        f"2 skills enabled, about {2 * each} tokens on every request (estimate). /skills to trim."
    )


def test_chat_18_the_hint_says_how_many_skills_the_catalogue_left_out(tmp_path: Path) -> None:
    enabled = _enabled(tmp_path, 2)
    assert skills_hint(enabled, 250, 5, left_out=3) == "3 left out of the agent's catalogue"
    hint = skills_hint(enabled, 250, 1, left_out=3)
    assert hint is not None
    assert hint.endswith("; 3 left out of the agent's catalogue")
