"""Acceptance tests for the skill review text and the skill list (docs/PLAN.md, CHAT 7, 8, 10)."""

import tempfile
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from agentos.skills.checks import CheckedSkill, check
from agentos.skills.library import find
from agentos.skills.review import file_changes, list_lines, review_text

RLO = chr(0x202E)


def make(parent: Path, name: str, files: dict[str, str], header: str = "") -> Path:
    folder = parent / name
    folder.mkdir(parents=True)
    manifest = files.pop("SKILL.md", f"Body of {name}.\n")
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Does a job.\n{header}---\n{manifest}"
    )
    for path, text in files.items():
        (folder / path).write_text(text)
    return folder


def test_chat_7_the_review_shows_everything_the_user_must_see(tmp_path: Path) -> None:
    folder = make(
        tmp_path,
        "report",
        {"run.sh": "#!/bin/sh\necho hi\n", "notes.txt": "plain\n"},
        header="allowed-tools: shell read_file\n",
    )
    checked = check(folder)
    text = review_text(checked, source=str(folder), commit=None, old=None, description_chars=250)
    for fact in ("report", "Does a job.", str(folder), "shell", "read_file", checked.hash):
        assert fact in text
    assert "Body of report." in text
    assert "estimate" in text
    script_line = next(line for line in text.splitlines() if "run.sh" in line)
    note_line = next(line for line in text.splitlines() if "notes.txt" in line)
    assert "script" in script_line.lower()
    assert "script" not in note_line.lower()


def test_chat_7_the_review_names_the_commit_when_there_is_one(tmp_path: Path) -> None:
    checked = check(make(tmp_path, "report", {}))
    text = review_text(checked, source="s", commit="a" * 40, old=None, description_chars=250)
    assert "a" * 40 in text


def test_chat_7_the_review_warns_that_a_command_in_the_text_is_never_run(tmp_path: Path) -> None:
    plain = check(make(tmp_path / "a", "report", {}))
    risky = check(make(tmp_path / "b", "report", {"SKILL.md": "run !`ls` now\n"}))
    assert "never run" not in review_text(
        plain, source="s", commit=None, old=None, description_chars=250
    )
    assert "never run" in review_text(
        risky, source="s", commit=None, old=None, description_chars=250
    )


def test_chat_7_the_whole_skill_text_is_shown_with_hiding_characters_written_out(
    tmp_path: Path,
) -> None:
    checked = check(make(tmp_path, "report", {"SKILL.md": f"line one\nline {RLO}two\n"}))
    text = review_text(checked, source="s", commit=None, old=None, description_chars=250)
    assert "line one\nline \\u{202E}two" in text
    assert RLO not in text


def test_chat_8_an_update_review_lists_files_added_removed_and_changed(tmp_path: Path) -> None:
    old = check(
        make(tmp_path / "old", "report", {"gone.txt": "x", "same.txt": "s", "edit.txt": "1"})
    )
    new = check(
        make(tmp_path / "new", "report", {"new.txt": "y", "same.txt": "s", "edit.txt": "2"})
    )
    assert file_changes(old, new) == (("new.txt",), ("gone.txt",), ("edit.txt",))
    text = review_text(new, source="s", commit=None, old=old, description_chars=250)
    for path, word in (("new.txt", "added"), ("gone.txt", "removed"), ("edit.txt", "changed")):
        line = next(line for line in text.splitlines() if path in line and word in line.lower())
        assert path in line
    assert "same.txt" in text  # still listed among the files, but not as a change
    assert not any("same.txt" in line and "changed" in line.lower() for line in text.splitlines())


def test_chat_10_the_list_shows_state_and_labelled_estimates(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "listed"
    make(folder, "report", {})
    found = find(home, [folder])
    (line,) = list_lines(found, 250, builtins=())
    assert "report" in line
    assert "needs review" in line
    assert "estimate" in line
    assert "tokens" in line


def test_chat_9_the_list_shows_a_name_a_built_in_command_hides(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "listed"
    make(folder, "status", {})
    (line,) = list_lines(find(home, [folder]), 250, builtins=("status",))
    assert "built-in" in line


def test_chat_8_a_skill_that_cannot_be_checked_shows_why(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    folder = tmp_path / "listed" / "broken"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("no header")
    (line,) = list_lines(find(home, [folder.parent]), 250, builtins=())
    assert "broken" in line
    assert "header" in line


@given(
    st.dictionaries(st.sampled_from(["a.txt", "b.txt", "c.txt"]), st.binary(max_size=3)),
    st.dictionaries(st.sampled_from(["a.txt", "b.txt", "c.txt"]), st.binary(max_size=3)),
)
def test_chat_8_every_file_is_added_removed_changed_or_unchanged_never_two(
    before: dict[str, bytes], after: dict[str, bytes]
) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        sides: list[CheckedSkill] = []
        for label, files in (("o", before), ("n", after)):
            folder = root / label / "report"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("---\nname: report\ndescription: d\n---\nb\n")
            for path, data in files.items():
                (folder / path).write_bytes(data)
            sides.append(check(folder))
        added, removed, changed = file_changes(sides[0], sides[1])
    assert set(added) == after.keys() - before.keys()
    assert set(removed) == before.keys() - after.keys()
    assert set(changed) == {p for p in before.keys() & after.keys() if before[p] != after[p]}


def test_chat_7_the_review_reads_in_this_order(tmp_path: Path) -> None:
    folder = make(
        tmp_path,
        "report",
        {"SKILL.md": "Do it.  \n\n", "run.sh": "#!/bin/sh\n"},
        header="allowed-tools: shell read_file\n",
    )
    checked = check(folder)
    text = review_text(checked, source="/s/report", commit="c" * 40, old=None, description_chars=3)
    manifest = next(f for f in checked.files if f.path == "SKILL.md")
    assert text.splitlines() == [
        "Name: report",
        "Description: Does a job.",
        "Source: /s/report",
        f"Commit: {'c' * 40}",
        "Expects these tools: shell, read_file (this never changes what you are asked)",
        "Files (2):",
        f"  SKILL.md  {len(manifest.data)} bytes",
        "  run.sh  10 bytes  SCRIPT",
        f"Hash: {checked.hash}",
        "Tokens: catalogue about 3 tokens, loaded about 3 tokens (estimate)",
        "SKILL.md, whole:",
        "-----",
        "---",
        "name: report",
        "description: Does a job.",
        "allowed-tools: shell read_file",
        "---",
        "Do it.  ",
        "-----",
    ]


def test_chat_7_a_skill_without_a_tools_line_says_none_are_listed(tmp_path: Path) -> None:
    checked = check(make(tmp_path, "report", {}))
    text = review_text(checked, source="s", commit=None, old=None, description_chars=250)
    assert "Expects these tools: none listed (this never changes what you are asked)" in text
    assert "Commit:" not in text


def test_chat_21_the_list_puts_the_most_loaded_skills_first_and_keeps_name_order_among_equals(
    tmp_path: Path,
) -> None:
    for name in ("alpha", "beta", "gamma", "delta"):
        make(tmp_path, name, {})
    lines = list_lines(
        find(tmp_path / "none", [tmp_path]), 250, builtins=(), loads={"gamma": 5, "delta": 2}
    )
    assert [line.split()[0] for line in lines] == ["gamma", "delta", "alpha", "beta"]
