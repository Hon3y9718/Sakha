"""Acceptance tests for skill drafts (docs/PLAN.md, CHAT 24)."""

import json
import stat
import uuid
from pathlib import Path

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from agentos.skills.checks import check
from agentos.skills.drafts import (
    MAX_DRAFT_BYTES,
    MAX_DRAFTS,
    DraftError,
    drafts_dir,
    list_drafts,
    read_draft,
    remove_draft,
    save_draft,
)
from agentos.skills.library import State, find, offered, skills_dir
from agentos.skills.lock import read_lock
from agentos.skills.skill import SkillError, parse_skill


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_chat_24_draft_is_written_private_and_parses(tmp_path: Path) -> None:
    save_draft(tmp_path, "weekly-mail", "Summarise mail.", "Step one.\n\tindented\n")
    folder = tmp_path / "skill-drafts" / "weekly-mail"
    assert sorted(p.name for p in folder.iterdir()) == ["SKILL.md"]
    assert mode(folder / "SKILL.md") == 0o600
    assert mode(folder) == 0o700
    assert mode(drafts_dir(tmp_path)) == 0o700
    skill = check(folder).skill
    assert (skill.name, skill.description, skill.body) == (
        "weekly-mail",
        "Summarise mail.",
        "Step one.\n\tindented\n",
    )


@pytest.mark.parametrize(
    ("name", "description", "body"),
    [
        ("Bad Name", "d", "b"),
        ("../escape", "d", "b"),
        ("", "d", "b"),
        ("ok", "", "b"),
        ("ok", "two\nlines", "b"),
        ("ok", "x" * 2000, "b"),
        ("ok", "d", "\x07 bell"),
    ],
)
def test_chat_24_invalid_draft_is_refused_and_nothing_is_written(
    tmp_path: Path, name: str, description: str, body: str
) -> None:
    with pytest.raises(DraftError):
        save_draft(tmp_path, name, description, body)
    assert list_drafts(tmp_path) == ()
    assert not list(tmp_path.rglob("*SKILL*"))


def test_chat_24_draft_with_dashes_in_body_still_parses(tmp_path: Path) -> None:
    save_draft(tmp_path, "dashes", "d: with colon # and hash", "---\nmore\n---\n")
    assert read_draft(tmp_path, "dashes").skill.body == "---\nmore\n---\n"
    assert read_draft(tmp_path, "dashes").skill.description == "d: with colon # and hash"


def test_chat_24_draft_over_64_kib_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DraftError):
        save_draft(tmp_path, "big", "d", "x" * MAX_DRAFT_BYTES)
    save_draft(tmp_path, "fits", "d", "x" * (MAX_DRAFT_BYTES - 200))
    assert (drafts_dir(tmp_path) / "fits" / "SKILL.md").stat().st_size <= MAX_DRAFT_BYTES


def test_chat_24_at_most_20_drafts_but_existing_one_can_be_replaced(tmp_path: Path) -> None:
    for i in range(MAX_DRAFTS):
        save_draft(tmp_path, f"d{i}", "d", "b")
    with pytest.raises(DraftError):
        save_draft(tmp_path, "one-more", "d", "b")
    save_draft(tmp_path, "d3", "d", "new body")
    assert read_draft(tmp_path, "d3").skill.body == "new body"
    assert len(list_drafts(tmp_path)) == MAX_DRAFTS


def test_chat_24_same_name_replaces_the_draft(tmp_path: Path) -> None:
    save_draft(tmp_path, "a", "first", "one")
    save_draft(tmp_path, "a", "second", "two")
    assert read_draft(tmp_path, "a").skill.description == "second"
    assert [p.name for p in (drafts_dir(tmp_path) / "a").iterdir()] == ["SKILL.md"]


def test_chat_24_draft_is_never_offered_or_installed(tmp_path: Path) -> None:
    save_draft(tmp_path, "secret-plan", "d", "b")
    found = find(tmp_path, [])
    assert found == ()
    assert offered(found, []) == ()
    assert not skills_dir(tmp_path).exists()
    assert not (tmp_path / "skills.lock").exists()
    assert read_lock(tmp_path) == ()


def test_chat_24_draft_does_not_touch_an_installed_skill(tmp_path: Path) -> None:
    installed = skills_dir(tmp_path) / "mine"
    installed.mkdir(parents=True)
    (installed / "SKILL.md").write_text("---\nname: mine\ndescription: d\n---\nB\n")
    save_draft(tmp_path, "mine", "other", "other body")
    assert "other" not in (installed / "SKILL.md").read_text()
    assert [s.state for s in find(tmp_path, [])] == [State.NEEDS_REVIEW]


def test_chat_24_symlinked_drafts_folder_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    drafts_dir(tmp_path).symlink_to(elsewhere)
    with pytest.raises(DraftError):
        save_draft(tmp_path, "a", "d", "b")
    assert list(elsewhere.iterdir()) == []


def test_chat_24_symlinked_draft_folder_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    drafts_dir(tmp_path).mkdir(mode=0o700)
    (drafts_dir(tmp_path) / "a").symlink_to(elsewhere)
    with pytest.raises(DraftError):
        save_draft(tmp_path, "a", "d", "b")
    assert list(elsewhere.iterdir()) == []


def test_chat_24_symlinked_skill_file_is_replaced_not_followed(tmp_path: Path) -> None:
    target = tmp_path / "target.txt"
    target.write_text("keep")
    folder = drafts_dir(tmp_path) / "a"
    folder.mkdir(parents=True, mode=0o700)
    (folder / "SKILL.md").symlink_to(target)
    save_draft(tmp_path, "a", "d", "b")
    assert target.read_text() == "keep"
    assert not (folder / "SKILL.md").is_symlink()


def test_chat_24_list_ignores_stray_entries(tmp_path: Path) -> None:
    save_draft(tmp_path, "b", "d", "b")
    save_draft(tmp_path, "a", "d", "b")
    (drafts_dir(tmp_path) / "Not A Name").mkdir()
    (drafts_dir(tmp_path) / "file").write_text("x")
    assert list_drafts(tmp_path) == ("a", "b")


def test_chat_24_reading_a_missing_or_broken_draft_fails(tmp_path: Path) -> None:
    with pytest.raises(DraftError):
        read_draft(tmp_path, "nope")
    with pytest.raises(DraftError):
        read_draft(tmp_path, "../x")
    save_draft(tmp_path, "a", "d", "b")
    (drafts_dir(tmp_path) / "a" / "SKILL.md").write_text("not a skill")
    with pytest.raises(DraftError):
        read_draft(tmp_path, "a")


def test_chat_24_read_sees_the_users_edit(tmp_path: Path) -> None:
    save_draft(tmp_path, "a", "d", "b")
    (drafts_dir(tmp_path) / "a" / "SKILL.md").write_text(
        "---\nname: a\ndescription: x\n---\nedited\n"
    )
    assert read_draft(tmp_path, "a").skill.body == "edited\n"


def test_chat_24_remove_moves_the_draft_to_the_trash(tmp_path: Path) -> None:
    save_draft(tmp_path, "a", "d", "b")
    trashed: list[str] = []
    remove_draft(tmp_path, "a", trashed.append)
    assert trashed == [str(drafts_dir(tmp_path) / "a")]


def test_chat_24_remove_failure_or_unknown_name_is_an_error(tmp_path: Path) -> None:
    save_draft(tmp_path, "a", "d", "b")

    def broken(path: str) -> None:
        raise OSError("no trash")

    with pytest.raises(DraftError):
        remove_draft(tmp_path, "a", broken)
    with pytest.raises(DraftError):
        remove_draft(tmp_path, "missing", lambda path: None)
    with pytest.raises(DraftError):
        remove_draft(tmp_path, "../skills", lambda path: None)
    assert list_drafts(tmp_path) == ("a",)


@pytest.mark.parametrize("name", ["../skills", "../../Documents", "a/b", "/etc", ".", "..", ""])
def test_chat_8_a_draft_name_that_is_not_a_skill_name_reads_and_removes_nothing(
    tmp_path: Path, name: str
) -> None:
    save_draft(tmp_path, "a", "d", "b")
    (tmp_path / "skills").mkdir()
    trashed: list[str] = []
    with pytest.raises(DraftError):
        read_draft(tmp_path, name)
    with pytest.raises(DraftError):
        remove_draft(tmp_path, name, trashed.append)
    assert trashed == []


def test_chat_24_description_with_emoji_is_saved_unchanged(tmp_path: Path) -> None:
    save_draft(tmp_path, "weekly-report", "Weekly report \U0001f4c8", "Body.\n")
    assert read_draft(tmp_path, "weekly-report").skill.description == "Weekly report \U0001f4c8"


@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(description=st.text(st.characters(exclude_categories=("Cc", "Cs", "Zl", "Zp")), max_size=80))
def test_chat_24_any_description_a_skill_file_accepts_is_saved_unchanged(
    tmp_path: Path, description: str
) -> None:
    direct = f"---\nname: abc\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\nB\n"
    try:
        parse_skill(direct, "abc")
    except SkillError:
        assume(False)
    home = tmp_path / uuid.uuid4().hex
    home.mkdir()
    save_draft(home, "abc", description, "B\n")
    assert read_draft(home, "abc").skill.description == description


@pytest.mark.parametrize("separator", ["\x85", "\u2028", "\u2029"])
def test_chat_24_description_with_a_line_separator_is_refused_not_altered(
    tmp_path: Path, separator: str
) -> None:
    with pytest.raises(DraftError):
        save_draft(tmp_path, "weekly-report", f"one{separator}two", "Body.\n")
    assert not list_drafts(tmp_path)
