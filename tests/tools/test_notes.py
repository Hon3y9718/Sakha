"""Acceptance tests for reading project notes (docs/PLAN.md, CODE 8)."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from agentos.tools.folders import AllowedFolders
from agentos.tools.notes import MAX_NOTE_BYTES, MAX_NOTE_FOLDERS, load_notes


@contextmanager
def folders_of(tmp_path: Path, *names: str) -> Generator[AllowedFolders]:
    paths: list[Path] = []
    for name in names:
        (tmp_path / name).mkdir(exist_ok=True)
        paths.append(tmp_path / name)
    folders = AllowedFolders(paths, tmp_path, tmp_path / "home")
    try:
        yield folders
    finally:
        folders.close()


def test_code_8_the_notes_at_the_top_of_an_allowed_folder_are_read(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "AGENTOS.md").write_text("Use tabs.")
    with folders_of(tmp_path, "work") as folders:
        notes = load_notes(folders)
    assert [(note.path, note.text) for note in notes] == [
        (str((tmp_path / "work").resolve() / "AGENTOS.md"), "Use tabs.")
    ]


def test_code_8_only_the_first_8_kb_are_read_and_the_cut_keeps_whole_characters(
    tmp_path: Path,
) -> None:
    (tmp_path / "work").mkdir()
    # "é" is two bytes, so the byte limit falls in the middle of one
    (tmp_path / "work" / "AGENTOS.md").write_bytes(b"a" + "é".encode() * MAX_NOTE_BYTES)
    with folders_of(tmp_path, "work") as folders:
        (note,) = load_notes(folders)
    assert note.text == "a" + "é" * ((MAX_NOTE_BYTES - 1) // 2)


def test_code_8_a_file_of_exactly_8_kb_is_read_whole_with_a_broken_last_character_replaced(
    tmp_path: Path,
) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "AGENTOS.md").write_bytes(b"a" * (MAX_NOTE_BYTES - 1) + b"\xc3")
    with folders_of(tmp_path, "work") as folders:
        (note,) = load_notes(folders)
    assert note.text == "a" * (MAX_NOTE_BYTES - 1) + "�"


def test_code_8_only_the_first_three_allowed_folders_are_looked_at(tmp_path: Path) -> None:
    names = [f"f{i}" for i in range(MAX_NOTE_FOLDERS + 1)]
    for name in names:
        (tmp_path / name).mkdir()
        (tmp_path / name / "AGENTOS.md").write_text(name)
    with folders_of(tmp_path, *names) as folders:
        notes = load_notes(folders)
    assert [note.text for note in notes] == names[:MAX_NOTE_FOLDERS]


def test_code_8_a_missing_note_is_skipped_and_the_others_still_load(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "AGENTOS.md").write_text("b notes")
    with folders_of(tmp_path, "a", "b") as folders:
        notes = load_notes(folders)
    assert [note.text for note in notes] == ["b notes"]


def test_code_8_a_symlinked_note_is_skipped(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("not for the model")
    (tmp_path / "work").mkdir()
    os.symlink(tmp_path / "secret.txt", tmp_path / "work" / "AGENTOS.md")
    with folders_of(tmp_path, "work") as folders:
        assert load_notes(folders) == ()


def test_code_8_a_note_that_is_not_a_regular_file_is_skipped(tmp_path: Path) -> None:
    (tmp_path / "work" / "AGENTOS.md").mkdir(parents=True)
    (tmp_path / "pipe").mkdir()
    os.mkfifo(tmp_path / "pipe" / "AGENTOS.md")
    with folders_of(tmp_path, "work", "pipe") as folders:
        assert load_notes(folders) == ()


def test_code_8_an_unreadable_note_is_skipped(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    note = tmp_path / "work" / "AGENTOS.md"
    note.write_text("hidden")
    note.chmod(0)
    try:
        with folders_of(tmp_path, "work") as folders:
            assert load_notes(folders) == ()
    finally:
        note.chmod(0o600)


def test_code_8_invalid_utf8_is_replaced_not_refused(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "AGENTOS.md").write_bytes(b"ok \xff\xfe end")
    with folders_of(tmp_path, "work") as folders:
        (note,) = load_notes(folders)
    assert note.text == "ok �� end"
