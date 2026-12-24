"""Acceptance tests for finding, installing and changing skills (docs/PLAN.md, CHAT 6, 7, 8, 9)."""

import dataclasses
import re
import shutil
import stat
import zipfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.config import SKILL_NAME_PATTERN
from agentos.skills.checks import CheckedSkill, SkillFile, check
from agentos.skills.library import (
    FoundSkill,
    LibraryError,
    State,
    approve,
    find,
    install,
    offered,
    remove,
    set_enabled,
    skill_message,
    skills_dir,
    update,
)
from agentos.skills.lock import LockEntry, LockError, read_lock, write_lock

NOW = 1_700_000_000_000


def skill_md(name: str, description: str = "Does a job.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\nBody of {name}.\n"


def make_skill(parent: Path, name: str, extra: dict[str, str] | None = None) -> Path:
    folder = parent / name
    (folder).mkdir(parents=True)
    (folder / "SKILL.md").write_text(skill_md(name))
    for path, text in (extra or {}).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text)
    return folder


def installed(home: Path, name: str, **files: str) -> Path:
    """Installs a skill the proper way and returns its folder."""
    source = make_skill(home.parent / "sources", name, files)
    install(home, check(source), str(source), None, NOW)
    return skills_dir(home) / name


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "agentos"
    path.mkdir()
    return path


def states(home: Path, folders: list[Path] | None = None) -> dict[tuple[str, Path], State]:
    return {(f.name, f.folder.parent): f.state for f in find(home, folders or [])}


# CHAT 7: install writes only when asked, and what was checked


def test_chat_7_checking_a_skill_writes_nothing(home: Path, tmp_path: Path) -> None:
    source = make_skill(tmp_path / "src", "report")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    check(source)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
    assert not (home / "skills").exists()


def test_chat_7_install_keeps_the_files_privately_and_records_and_enables_the_skill(
    home: Path, tmp_path: Path
) -> None:
    source = make_skill(
        tmp_path / "src", "report", {"notes/ref.md": "ref", "run.sh": "#!/bin/sh\n"}
    )
    checked = check(source)
    entry = install(home, checked, str(source), "a" * 40, NOW)
    folder = skills_dir(home) / "report"
    assert (folder / "notes" / "ref.md").read_text() == "ref"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "notes").stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "SKILL.md").stat().st_mode) == 0o600
    assert stat.S_IMODE((folder / "notes" / "ref.md").stat().st_mode) == 0o600
    assert stat.S_IMODE(skills_dir(home).stat().st_mode) == 0o700
    assert entry == LockEntry(
        name="report",
        source=str(source),
        commit="a" * 40,
        hash=checked.hash,
        enabled=True,
        installed_at=NOW,
    )
    assert read_lock(home) == (entry,)
    assert [p.name for p in skills_dir(home).iterdir()] == ["report"]


def test_chat_7_a_skill_with_deeply_nested_files_is_kept_and_a_new_home_is_made(
    tmp_path: Path,
) -> None:
    source = make_skill(tmp_path / "src", "report", {"a/b/c/deep.md": "deep"})
    new_home = tmp_path / "fresh" / "agentos"
    install(new_home, check(source), str(source), None, NOW)
    folder = new_home / "skills" / "report"
    assert (folder / "a" / "b" / "c" / "deep.md").read_text() == "deep"
    assert stat.S_IMODE((folder / "a" / "b" / "c").stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "a" / "b").stat().st_mode) == 0o700


def test_chat_7_a_failure_while_writing_leaves_no_half_written_folder(
    home: Path, tmp_path: Path
) -> None:
    checked = check(make_skill(tmp_path / "s", "report"))
    clash = (SkillFile("x", b"1", False), SkillFile("x/y", b"2", False))  # a file, then inside it
    broken = dataclasses.replace(checked, files=(*checked.files, *clash))
    with pytest.raises(LibraryError, match="report"):
        install(home, broken, "s", None, NOW)
    assert list(skills_dir(home).iterdir()) == []
    assert read_lock(home) == ()


def test_chat_7_a_zip_installs_the_same_way(home: Path, tmp_path: Path) -> None:
    archive = tmp_path / "report.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("SKILL.md", skill_md("report"))
        z.writestr("ref/a.md", "a")
    entry = install(home, check(archive), str(archive), None, NOW)
    assert (skills_dir(home) / "report" / "ref" / "a.md").read_text() == "a"
    assert [f.state for f in find(home, [])] == [State.ENABLED]
    assert entry.commit is None


def test_chat_7_what_is_installed_is_what_was_checked_even_if_the_source_changes_after(
    home: Path, tmp_path: Path
) -> None:
    source = make_skill(tmp_path / "src", "report")
    checked = check(source)
    (source / "SKILL.md").write_text(skill_md("report", "Changed after the review."))
    install(home, checked, str(source), None, NOW)
    assert check(skills_dir(home) / "report").hash == checked.hash


def test_chat_7_an_installed_name_is_refused_pointing_to_update_and_nothing_changes(
    home: Path, tmp_path: Path
) -> None:
    folder = installed(home, "report")
    before = (read_lock(home), (folder / "SKILL.md").read_text())
    other = make_skill(tmp_path / "other", "report")
    (other / "SKILL.md").write_text(skill_md("report", "A different one."))
    with pytest.raises(LibraryError, match=r"/skills update report"):
        install(home, check(other), str(other), None, NOW)
    assert (read_lock(home), (folder / "SKILL.md").read_text()) == before


def test_chat_7_a_leftover_folder_of_that_name_is_not_overwritten(
    home: Path, tmp_path: Path
) -> None:
    (skills_dir(home) / "report").mkdir(parents=True)
    (skills_dir(home) / "report" / "mine.txt").write_text("keep")
    with pytest.raises(LibraryError, match=r"/skills update report"):
        install(home, check(make_skill(tmp_path / "s", "report")), "s", None, NOW)
    assert (skills_dir(home) / "report" / "mine.txt").read_text() == "keep"
    assert read_lock(home) == ()


def test_chat_7_a_damaged_lock_stops_the_install_before_anything_is_written(
    home: Path, tmp_path: Path
) -> None:
    (home / "skills.lock").write_text("{")
    with pytest.raises(LockError):
        install(home, check(make_skill(tmp_path / "s", "report")), "s", None, NOW)
    assert not (skills_dir(home) / "report").exists()


def test_chat_7_when_the_lock_cannot_be_written_the_skill_folder_is_not_left_behind(
    home: Path, tmp_path: Path
) -> None:
    checked = check(make_skill(tmp_path / "s", "report"))
    skills_dir(home).mkdir()
    home.chmod(0o500)  # the lock can be read (it is missing) but not written
    try:
        with pytest.raises(LockError):
            install(home, checked, "s", None, NOW)
    finally:
        home.chmod(0o700)
    assert list(skills_dir(home).iterdir()) == []


def test_chat_7_when_the_folder_cannot_be_written_nothing_is_recorded(
    home: Path, tmp_path: Path
) -> None:
    checked = check(make_skill(tmp_path / "s", "report"))
    skills_dir(home).mkdir()
    skills_dir(home).chmod(0o500)
    try:
        with pytest.raises(LibraryError, match="report"):
            install(home, checked, "s", None, NOW)
    finally:
        skills_dir(home).chmod(0o700)
    assert read_lock(home) == ()
    assert list(skills_dir(home).iterdir()) == []


# CHAT 6: finding skills, and when they are offered


def test_chat_6_an_installed_skill_is_enabled_and_offered_with_its_parsed_skill(
    home: Path,
) -> None:
    installed(home, "report")
    (found,) = find(home, [])
    assert (found.name, found.state, found.problem) == ("report", State.ENABLED, None)
    assert (home / "skills" / "report" / "SKILL.md").exists()
    assert found.folder == skills_dir(home) / "report"
    assert found.checked is not None
    assert found.checked.skill.description == "Does a job."
    assert found.entry is not None
    assert offered([found], []) == (found,)


def test_chat_6_with_no_lock_and_no_skills_folder_there_is_nothing(home: Path) -> None:
    assert find(home, []) == ()


def test_chat_6_skills_come_in_name_order(home: Path) -> None:
    for name in ("zeta", "alpha", "mid"):
        installed(home, name)
    assert [f.name for f in find(home, [])] == ["alpha", "mid", "zeta"]


@pytest.mark.parametrize("change", ["edit", "add", "remove", "rename"])
def test_chat_6_a_skill_whose_files_changed_needs_review_and_is_not_offered(
    home: Path, change: str
) -> None:
    folder = installed(home, "report", **{"ref.md": "ref"})
    if change == "edit":
        (folder / "ref.md").write_text("rex")
    elif change == "add":
        (folder / "new.md").write_text("n")
    elif change == "remove":
        (folder / "ref.md").unlink()
    else:
        (folder / "ref.md").rename(folder / "ref2.md")
    (found,) = find(home, [])
    assert found.state is State.NEEDS_REVIEW
    assert offered([found], []) == ()
    assert found.checked is not None  # the screen can still show what is there now


def test_chat_6_the_hash_is_checked_every_time_so_a_change_and_a_change_back_both_show(
    home: Path,
) -> None:
    folder = installed(home, "report", **{"ref.md": "ref"})
    (folder / "ref.md").write_text("rex")
    assert [f.state for f in find(home, [])] == [State.NEEDS_REVIEW]
    (folder / "ref.md").write_text("ref")
    assert [f.state for f in find(home, [])] == [State.ENABLED]


def test_chat_6_a_skill_folder_that_fails_the_check_needs_review_and_says_why(home: Path) -> None:
    folder = installed(home, "report")
    (folder / "link").symlink_to(folder / "SKILL.md")
    (found,) = find(home, [])
    assert found.state is State.NEEDS_REVIEW
    assert found.checked is None
    assert found.problem is not None
    assert "regular" in found.problem
    assert (found.name, found.folder) == ("report", folder)
    assert found.entry == read_lock(home)[0]


def test_chat_6_a_linked_skill_folder_is_never_enabled_even_if_the_lock_lists_it(
    home: Path, tmp_path: Path
) -> None:
    real = make_skill(tmp_path / "elsewhere", "linked")
    skills_dir(home).mkdir()
    (skills_dir(home) / "linked").symlink_to(real)
    entry = LockEntry(
        name="linked", source="x", commit=None, hash=check(real).hash, enabled=True,
        installed_at=NOW,
    )  # fmt: skip
    write_lock(home, [entry])
    assert [f.state for f in find(home, [])] == [State.NEEDS_REVIEW]


def test_chat_6_a_skill_in_a_listed_folder_that_was_never_reviewed_needs_review(
    home: Path, tmp_path: Path
) -> None:
    listed = tmp_path / "mine"
    make_skill(listed, "draft")
    (found,) = find(home, [listed])
    assert (found.state, found.entry) == (State.NEEDS_REVIEW, None)
    assert found.checked is not None
    assert offered([found], []) == ()


def test_chat_6_a_listed_skill_the_lock_lists_with_its_hash_is_enabled(
    home: Path, tmp_path: Path
) -> None:
    listed = tmp_path / "mine"
    checked = check(make_skill(listed, "draft"))
    entry = LockEntry(
        name="draft", source=str(listed), commit=None, hash=checked.hash, enabled=True,
        installed_at=NOW,
    )  # fmt: skip
    write_lock(home, [entry])
    (found,) = find(home, [listed])
    assert found.state is State.ENABLED
    assert found.folder == listed / "draft"
    write_lock(home, [entry.model_copy(update={"enabled": False})])
    assert [f.state for f in find(home, [listed])] == [State.DISABLED]


def test_chat_6_skills_in_the_working_folder_or_any_unlisted_place_are_never_found(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"
    make_skill(work, "sneaky")
    make_skill(work / "skills", "also-sneaky")
    monkeypatch.chdir(work)
    assert find(home, [tmp_path / "elsewhere"]) == ()


def test_chat_6_the_copy_in_the_home_folder_wins_and_the_other_is_hidden(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "report")
    listed = tmp_path / "mine"
    make_skill(listed, "report")
    make_skill(listed, "zzz-after")  # a hidden copy does not stop the search
    found = find(home, [listed])
    assert [(f.name, f.folder.parent, f.state) for f in found] == [
        ("report", skills_dir(home), State.ENABLED),
        ("report", listed, State.HIDDEN),
        ("zzz-after", listed, State.NEEDS_REVIEW),
    ]
    assert offered(found, []) == (found[0],)


def test_chat_6_the_first_listed_folder_wins_over_a_later_one(home: Path, tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    make_skill(one, "report")
    make_skill(two, "report")
    assert [(f.folder.parent, f.state) for f in find(home, [one, two])] == [
        (one, State.NEEDS_REVIEW),
        (two, State.HIDDEN),
    ]


def test_chat_6_a_home_copy_that_needs_review_still_hides_a_listed_one(
    home: Path, tmp_path: Path
) -> None:
    folder = installed(home, "report")
    (folder / "SKILL.md").write_text(skill_md("report", "Edited."))
    listed = tmp_path / "mine"
    make_skill(listed, "report")
    assert [f.state for f in find(home, [listed])] == [State.NEEDS_REVIEW, State.HIDDEN]


def test_chat_6_things_that_are_not_skill_folders_are_ignored(home: Path) -> None:
    installed(home, "report")
    root = skills_dir(home)
    (root / "stray.txt").write_text("x")
    (root / ".hidden").mkdir()
    (root / "Not A Name").mkdir()
    assert [f.name for f in find(home, [])] == ["report"]


def test_chat_6_a_damaged_lock_stops_everything_from_being_offered(home: Path) -> None:
    installed(home, "report")
    (home / "skills.lock").write_text("not json")
    with pytest.raises(LockError):
        find(home, [])


def test_chat_6_a_disabled_skill_is_offered_to_nobody(home: Path) -> None:
    installed(home, "report")
    set_enabled(home, "report", False)
    found = find(home, [])
    assert [f.state for f in found] == [State.DISABLED]
    assert offered(found, []) == ()


def test_chat_6_only_narrows_what_is_offered_and_empty_means_all(home: Path) -> None:
    for name in ("a", "b", "c"):
        installed(home, name)
    found = find(home, [])
    assert [f.name for f in offered(found, [])] == ["a", "b", "c"]
    assert [f.name for f in offered(found, ["c", "a", "nope"])] == ["a", "c"]


# CHAT 8: enable, disable, remove


def test_chat_8_enable_and_disable_change_only_that_skill_in_the_lock(home: Path) -> None:
    installed(home, "a")
    installed(home, "b")
    set_enabled(home, "a", False)
    assert {e.name: e.enabled for e in read_lock(home)} == {"a": False, "b": True}
    set_enabled(home, "a", True)
    assert {e.name: e.enabled for e in read_lock(home)} == {"a": True, "b": True}


def test_chat_8_enabling_an_unknown_skill_is_refused(home: Path) -> None:
    installed(home, "a")
    with pytest.raises(LibraryError, match="nope"):
        set_enabled(home, "nope", True)


class FakeTrash:
    """Stands in for the real Trash: moves the folder aside and records the call."""

    def __init__(self, where: Path, *, fail: bool = False) -> None:
        self.where = where
        self.fail = fail
        self.calls: list[str] = []

    def __call__(self, path: str) -> None:
        self.calls.append(path)
        if self.fail:
            raise OSError("trash is full")
        shutil.move(path, self.where)


def test_chat_8_remove_moves_the_folder_to_the_trash_and_drops_the_lock_entry(
    home: Path, tmp_path: Path
) -> None:
    folder = installed(home, "a")
    installed(home, "b")
    (tmp_path / "bin").mkdir()
    trash = FakeTrash(tmp_path / "bin")
    remove(home, "a", trash)
    assert trash.calls == [str(folder)]
    assert not folder.exists()
    assert (tmp_path / "bin" / "a" / "SKILL.md").exists()
    assert [e.name for e in read_lock(home)] == ["b"]
    assert [f.name for f in find(home, [])] == ["b"]


def test_chat_8_if_the_trash_fails_nothing_changes(home: Path, tmp_path: Path) -> None:
    folder = installed(home, "a")
    before = read_lock(home)
    with pytest.raises(LibraryError, match="move a to the Trash"):
        remove(home, "a", FakeTrash(tmp_path, fail=True))
    assert folder.exists()
    assert read_lock(home) == before


def test_chat_8_a_skill_that_is_not_installed_cannot_be_removed(home: Path, tmp_path: Path) -> None:
    trash = FakeTrash(tmp_path)
    with pytest.raises(LibraryError, match="nope"):
        remove(home, "nope", trash)
    assert trash.calls == []


def test_chat_8_removing_an_approved_listed_skill_only_drops_the_approval(
    home: Path, tmp_path: Path
) -> None:
    listed = tmp_path / "mine"
    checked = check(make_skill(listed, "draft"))
    write_lock(home, [LockEntry(
        name="draft", source="x", commit=None, hash=checked.hash, enabled=True, installed_at=NOW
    )])  # fmt: skip
    trash = FakeTrash(tmp_path)
    remove(home, "draft", trash)
    assert trash.calls == []
    assert (listed / "draft" / "SKILL.md").exists()
    assert [f.state for f in find(home, [listed])] == [State.NEEDS_REVIEW]


# CHAT 9: the message that runs a skill


def test_chat_9_the_message_names_the_skill_and_hash_and_says_the_user_installed_it() -> None:
    text = skill_message("report", "ab" * 32, "Do the thing.\n", "this week")
    assert "report" in text
    assert "ab" * 32 in text
    assert "reviewed and installed" in text
    assert "Do the thing." in text


@pytest.mark.parametrize("last", ["X", "it. ", "\t"])
def test_chat_9_only_line_ends_at_the_end_of_the_body_are_trimmed_before_the_prompt(
    last: str,
) -> None:
    text = skill_message("r", "h", f"\nDo {last}\n\n\n", "p")
    assert text.endswith(f'">\n\nDo {last}\n\nARGUMENTS: p\n</skill>')


def test_chat_9_arguments_replaces_every_placeholder_with_the_prompt() -> None:
    text = skill_message("r", "h", "Do $ARGUMENTS now. Again: $ARGUMENTS.", "mail")
    assert "Do mail now. Again: mail." in text
    assert "ARGUMENTS:" not in text


def test_chat_9_without_a_placeholder_the_prompt_is_appended() -> None:
    text = skill_message("r", "h", "Do it.", "this week's mail")
    assert "ARGUMENTS: this week's mail" in text
    assert text.index("Do it.") < text.index("ARGUMENTS: this week's mail")


def test_chat_9_a_prompt_that_contains_the_placeholder_is_not_expanded_again() -> None:
    text = skill_message("r", "h", "Do $ARGUMENTS.", "$ARGUMENTS and $ARGUMENTS")
    assert "Do $ARGUMENTS and $ARGUMENTS." in text


def test_chat_9_the_prompt_is_never_placed_outside_the_block_or_before_the_body() -> None:
    text = skill_message("r", "h", "Do it.", "PROMPT")
    assert text.index("PROMPT") < text.rindex("</skill>")
    assert text.index("<skill") < text.index("Do it.") < text.index("PROMPT")


# CHAT 6 and 8: update and review approval


def newer(tmp_path: Path, name: str = "report", **files: str) -> CheckedSkill:
    source = make_skill(tmp_path / "newer", name, files)
    (source / "SKILL.md").write_text(skill_md(name, "The new version."))
    return check(source)


def test_chat_8_update_replaces_the_files_and_the_entry_and_trashes_the_old_copy(
    home: Path, tmp_path: Path
) -> None:
    folder = installed(home, "report", **{"old.md": "old"})
    installed(home, "other")
    set_enabled(home, "report", False)
    old_entry = next(e for e in read_lock(home) if e.name == "report")
    before_other = next(e for e in read_lock(home) if e.name == "other")
    (tmp_path / "bin").mkdir()
    trash = FakeTrash(tmp_path / "bin")
    checked = newer(tmp_path, new_file="new")
    entry = update(home, checked, "elsewhere", "b" * 40, NOW + 5, trash)
    assert not (folder / "old.md").exists()
    assert (folder / "new_file").read_text() == "new"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "SKILL.md").stat().st_mode) == 0o600
    assert entry == LockEntry(
        name="report", source="elsewhere", commit="b" * 40, hash=checked.hash,
        enabled=False, installed_at=NOW + 5,
    )  # fmt: skip
    assert entry != old_entry
    assert read_lock(home) == (before_other, entry)  # sorted by name: other, report
    assert len(trash.calls) == 1
    (trashed,) = (tmp_path / "bin").iterdir()
    assert (trashed / "old.md").read_text() == "old"
    assert sorted(p.name for p in skills_dir(home).iterdir()) == ["other", "report"]
    assert [f.state for f in find(home, []) if f.name == "report"] == [State.DISABLED]


def test_chat_8_update_of_a_skill_that_is_not_installed_is_refused(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "other")
    trash = FakeTrash(tmp_path)
    with pytest.raises(LibraryError, match="report is not installed"):
        update(home, newer(tmp_path), "s", None, NOW, trash)
    assert trash.calls == []
    assert [p.name for p in skills_dir(home).iterdir()] == ["other"]


def test_chat_8_update_needs_both_the_lock_entry_and_the_folder(home: Path, tmp_path: Path) -> None:
    folder = installed(home, "report")
    stray = installed(home, "stray")
    write_lock(home, [e for e in read_lock(home) if e.name != "stray"])  # a folder, no entry
    shutil.rmtree(folder)  # an entry, no folder
    for name in ("report", "stray"):
        with pytest.raises(LibraryError, match=f"{name} is not installed"):
            update(home, newer(tmp_path, name), "s", None, NOW, FakeTrash(tmp_path))
    assert stray.exists()


def snapshot(home: Path, name: str) -> tuple[object, ...]:
    folder = skills_dir(home) / name
    files = {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    return (files, read_lock(home), sorted(p.name for p in skills_dir(home).iterdir()))


def test_chat_8_if_the_trash_fails_the_old_skill_stays_exactly_as_it_was(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "report", **{"old.md": "old"})
    before = snapshot(home, "report")
    with pytest.raises(LibraryError, match="move report to the Trash"):
        update(home, newer(tmp_path), "s", None, NOW, FakeTrash(tmp_path, fail=True))
    assert snapshot(home, "report") == before


def test_chat_8_if_the_lock_cannot_be_written_the_old_skill_stays_exactly_as_it_was(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "report", **{"old.md": "old"})
    before = snapshot(home, "report")
    trash = FakeTrash(tmp_path)
    home.chmod(0o500)
    try:
        with pytest.raises(LockError):
            update(home, newer(tmp_path), "s", None, NOW, trash)
    finally:
        home.chmod(0o700)
    assert snapshot(home, "report") == before
    assert trash.calls == []


def test_chat_8_if_the_new_files_cannot_be_written_the_old_skill_stays_exactly_as_it_was(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "report", **{"old.md": "old"})
    before = snapshot(home, "report")
    checked = newer(tmp_path)
    clash = (SkillFile("x", b"1", False), SkillFile("x/y", b"2", False))
    broken = dataclasses.replace(checked, files=(*checked.files, *clash))
    trash = FakeTrash(tmp_path)
    with pytest.raises(LibraryError, match="report"):
        update(home, broken, "s", None, NOW, trash)
    assert snapshot(home, "report") == before
    assert trash.calls == []


def test_chat_8_a_damaged_lock_stops_an_update_before_anything_changes(
    home: Path, tmp_path: Path
) -> None:
    installed(home, "report")
    (home / "skills.lock").write_text("{")
    with pytest.raises(LockError):
        update(home, newer(tmp_path), "s", None, NOW, FakeTrash(tmp_path))
    assert [p.name for p in skills_dir(home).iterdir()] == ["report"]


def found_one(home: Path, folders: list[Path], name: str = "report") -> FoundSkill:
    return next(f for f in find(home, folders) if f.name == name)


def test_chat_6_approving_a_listed_skill_records_its_hash_and_enables_it(
    home: Path, tmp_path: Path
) -> None:
    listed = tmp_path / "mine"
    make_skill(listed, "draft")
    found = found_one(home, [listed], "draft")
    assert found.checked is not None
    entry = approve(home, found, NOW)
    assert entry == LockEntry(
        name="draft", source=str(listed / "draft"), commit=None, hash=found.checked.hash,
        enabled=True, installed_at=NOW,
    )  # fmt: skip
    assert read_lock(home) == (entry,)
    assert found_one(home, [listed], "draft").state is State.ENABLED


def test_chat_6_approving_a_changed_skill_keeps_its_source_state_and_install_time(
    home: Path,
) -> None:
    folder = installed(home, "report")
    set_enabled(home, "report", False)
    before = read_lock(home)[0]
    (folder / "SKILL.md").write_text(skill_md("report", "Edited by me."))
    found = found_one(home, [])
    assert found.state is State.NEEDS_REVIEW
    assert found.checked is not None
    entry = approve(home, found, NOW + 9)
    assert entry == before.model_copy(update={"hash": found.checked.hash})
    assert read_lock(home) == (entry,)
    assert found_one(home, []).state is State.DISABLED


def test_chat_6_what_was_reviewed_is_what_is_approved_even_if_the_folder_changes_after(
    home: Path, tmp_path: Path
) -> None:
    listed = tmp_path / "mine"
    folder = make_skill(listed, "draft")
    found = found_one(home, [listed], "draft")
    (folder / "SKILL.md").write_text(skill_md("draft", "Changed after the review."))
    approve(home, found, NOW)
    assert found_one(home, [listed], "draft").state is State.NEEDS_REVIEW


def test_chat_6_only_a_checked_skill_that_needs_review_can_be_approved(
    home: Path, tmp_path: Path
) -> None:
    folder = installed(home, "report")
    listed = tmp_path / "mine"
    make_skill(listed, "report")
    enabled, hidden = find(home, [listed])
    set_enabled(home, "report", False)
    disabled = found_one(home, [])
    (folder / "link").symlink_to(folder / "SKILL.md")
    broken = found_one(home, [])
    assert (enabled.state, hidden.state, disabled.state) == (
        State.ENABLED,
        State.HIDDEN,
        State.DISABLED,
    )
    assert broken.state is State.NEEDS_REVIEW
    assert broken.checked is None
    before = read_lock(home)
    for refused in (enabled, hidden, disabled, broken):
        with pytest.raises(LibraryError, match="report"):
            approve(home, refused, NOW)
    assert read_lock(home) == before


BAD_NAMES = [
    "../config.toml",
    "../../Documents",
    "a/b",
    "/etc",
    ".",
    "..",
    "",
    "a\x1bb",
    "A",
    "a--b",
]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_chat_8_a_name_that_is_not_a_skill_name_removes_nothing_outside_the_skills_folder(
    home: Path, tmp_path: Path, name: str
) -> None:
    installed(home, "a")
    outside = home / "config.toml"
    outside.write_text("keep")
    (home / "Documents").mkdir()
    before = read_lock(home)
    trash = FakeTrash(tmp_path)
    with pytest.raises(LibraryError, match="not a skill name"):
        remove(home, name, trash)
    assert trash.calls == []
    assert outside.exists()
    assert (home / "Documents").is_dir()
    assert read_lock(home) == before


@given(name=st.text().filter(lambda text: re.fullmatch(SKILL_NAME_PATTERN, text) is None))
@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_chat_8_any_name_that_breaks_the_rule_is_refused_before_the_disk_is_read(
    home: Path, name: str
) -> None:
    # A damaged lock would raise LockError if the lock were read first.
    (home / "skills.lock").write_text("not json")
    with pytest.raises(LibraryError, match="not a skill name"):
        remove(home, name, FakeTrash(home))


def test_chat_8_a_name_longer_than_the_limit_is_refused(home: Path) -> None:
    with pytest.raises(LibraryError, match="not a skill name"):
        remove(home, "a" * 65, FakeTrash(home))


def test_chat_8_a_name_of_exactly_the_limit_is_a_skill_name(home: Path) -> None:
    with pytest.raises(LibraryError, match="is not installed"):
        remove(home, "a" * 64, FakeTrash(home))
