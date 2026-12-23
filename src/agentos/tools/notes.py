"""Project notes: the AGENTOS.md file at the top of an allowed folder."""

from __future__ import annotations

import codecs

from agentos.core.prompt import ProjectNote
from agentos.core.tools import ToolError
from agentos.tools.files import read_head
from agentos.tools.folders import AllowedFolders

NOTES_NAME = "AGENTOS.md"
MAX_NOTE_BYTES = 8 * 1024  # most of one file that is read
MAX_NOTE_FOLDERS = 3  # how many allowed folders are looked in


def load_notes(folders: AllowedFolders) -> tuple[ProjectNote, ...]:
    """The notes of the first allowed folders; a file that cannot be read safely is skipped."""
    notes: list[ProjectNote] = []
    for folder in folders.paths[:MAX_NOTE_FOLDERS]:
        try:
            with folders.resolve(f"{folder}/{NOTES_NAME}") as target:
                data = read_head(target, MAX_NOTE_BYTES + 1)
                path = target.path
        except ToolError, OSError:
            continue
        cut = len(data) > MAX_NOTE_BYTES
        # An unfinished character at the cut is dropped; bad bytes elsewhere become U+FFFD.
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        notes.append(ProjectNote(path, decoder.decode(data[:MAX_NOTE_BYTES], final=not cut)))
    return tuple(notes)
