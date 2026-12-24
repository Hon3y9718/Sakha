"""`@` completion: paths inside the allowed folders to insert into the message."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from agentos.core.tools import ToolError
from agentos.tools.files import visible_entries
from agentos.tools.folders import AllowedFolders

MAX_COMPLETIONS = 50


@dataclass(frozen=True, slots=True)
class Mention:
    """An `@word` being typed: where its `@` is and what follows it up to the cursor."""

    start: int
    partial: str


def mention_at(text: str, cursor: int) -> Mention | None:
    """The `@word` that ends at the cursor, or None if the cursor is not in one."""
    start = cursor
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    word = text[start:cursor]
    return Mention(start, word[1:]) if word.startswith("@") else None


def completions(partial: str, folders: AllowedFolders) -> list[str]:
    """Up to 50 paths that continue `partial`, in name order; a folder ends with `/`.

    Only unprotected, non-symlink entries inside the allowed folders are listed.
    """
    folder, slash, prefix = partial.rpartition("/")
    if not slash:
        folder = "."
    try:
        with folders.resolve(folder) as target:
            entries = visible_entries(target)
    except ToolError:
        return []
    shown = partial[: len(partial) - len(prefix)]
    found = [
        shown + name + ("/" if kind == "dir" else "")
        for name, kind in entries
        if kind in ("file", "dir")
        and name.casefold().startswith(prefix.casefold())
        and not any(unicodedata.category(c) == "Cc" for c in name)
    ]
    return found[:MAX_COMPLETIONS]
