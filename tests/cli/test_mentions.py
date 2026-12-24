"""Acceptance tests for `@` completion (docs/PLAN.md, CHAT 30)."""

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.mentions import MAX_COMPLETIONS, Mention, completions, mention_at
from agentos.tools.folders import AllowedFolders


@pytest.fixture
def folders(tmp_path: Path) -> Iterator[AllowedFolders]:
    base = tmp_path.resolve()
    work, other, outside = base / "work", base / "other", base / "outside"
    for folder in (
        work / "sub" / "deep",
        work / ".ssh",
        work / ".agentos-quarantine",
        other,
        outside,
    ):
        folder.mkdir(parents=True)
    for name in ("b.txt", "a.txt", ".env", ".env.local", "sub/inner.md", "sub/Inner2.md"):
        (work / name).write_text("x")
    (work / "sub" / ".env").write_text("x")
    (work / "link").symlink_to(outside)
    (work / "filelink").symlink_to(work / "a.txt")
    (work / "a\nb").write_text("x")
    (other / "o.txt").write_text("x")
    allowed = AllowedFolders([work, other], home=base / "home", agentos_home=base / "state")
    yield allowed
    allowed.close()


def test_chat_30_nothing_typed_lists_the_first_folder_in_name_order_folders_marked(
    folders: AllowedFolders,
) -> None:
    assert completions("", folders) == ["a.txt", "b.txt", "sub/"]


def test_chat_30_a_prefix_filters_ignoring_case_and_keeps_the_typed_folder(
    folders: AllowedFolders,
) -> None:
    assert completions("sub/in", folders) == ["sub/Inner2.md", "sub/inner.md"]
    assert completions("su", folders) == ["sub/"]


def test_chat_30_an_absolute_path_inside_another_allowed_folder_completes(
    folders: AllowedFolders,
) -> None:
    other = folders.paths[1]
    assert completions(other + "/", folders) == [other + "/o.txt"]


@pytest.mark.parametrize(
    "partial", [".", ".e", ".s", ".a", "sub/.e", ".ssh/", ".agentos-quarantine/"]
)
def test_chat_30_protected_names_and_the_quarantine_folder_are_never_listed(
    folders: AllowedFolders, partial: str
) -> None:
    assert completions(partial, folders) == []


def test_chat_30_symlinks_and_names_with_control_characters_are_never_listed(
    folders: AllowedFolders,
) -> None:
    listed = completions("", folders)
    assert "link" not in listed
    assert "filelink" not in listed
    assert completions("link/", folders) == []
    assert all("\n" not in name for name in listed)


@pytest.mark.parametrize(
    "partial",
    ["../", "sub/../", "../outside/", "/", "/etc/", "/tmp/", "~/", "a\x00", "sub\x1b/", "x" * 5000],
)
def test_chat_30_dotdot_outside_paths_and_control_characters_list_nothing(
    folders: AllowedFolders, partial: str
) -> None:
    assert completions(partial, folders) == []


def test_chat_30_at_most_fifty_are_listed(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    (base / "w").mkdir()
    for number in range(MAX_COMPLETIONS + 10):
        (base / "w" / f"f{number:03}").write_text("")
    allowed = AllowedFolders([base / "w"], home=base, agentos_home=base / "s")
    try:
        listed = completions("", allowed)
    finally:
        allowed.close()
    assert listed == [f"f{number:03}" for number in range(MAX_COMPLETIONS)]


@given(st.text(max_size=40))
def test_chat_30_anything_listed_is_a_real_non_symlink_inside_the_folders(partial: str) -> None:
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw).resolve()
        (base / "w" / "d").mkdir(parents=True)
        (base / "w" / "f").write_text("")
        (base / "o").mkdir()
        (base / "w" / "l").symlink_to(base / "o")
        allowed = AllowedFolders([base / "w"], home=base, agentos_home=base / "s")
        try:
            listed = completions(partial, allowed)
        finally:
            allowed.close()
        assert len(listed) <= MAX_COMPLETIONS
        for item in listed:
            assert ".." not in item.split("/")
            assert item.rstrip("/") not in ("l", "")
            assert not any(ord(char) < 32 for char in item)


# finding the word at the cursor


@pytest.mark.parametrize(
    ("text", "cursor", "expected"),
    [
        ("look at @sr", 11, Mention(8, "sr")),
        ("@", 1, Mention(0, "")),
        ("a @dir/f and more", 8, Mention(2, "dir/f")),
        ("look at @sr", 10, Mention(8, "s")),
        ("line\n@x", 7, Mention(5, "x")),
    ],
)
def test_chat_30_the_word_being_typed_is_found_at_the_cursor(
    text: str, cursor: int, expected: Mention
) -> None:
    assert mention_at(text, cursor) == expected


@pytest.mark.parametrize(
    ("text", "cursor"),
    [("no mention", 10), ("mail me@host", 12), ("@a b", 4), ("", 0), ("@a", 0), ("a @b ", 5)],
)
def test_chat_30_no_mention_when_the_cursor_is_not_in_an_at_word(text: str, cursor: int) -> None:
    assert mention_at(text, cursor) is None
