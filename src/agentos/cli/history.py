"""The messages you sent, kept per working folder so Up and Down can bring them back."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from agentos.core.secrets import Redactor

MAX_ENTRIES = 1000
MAX_CHARS = 20_000


def history_path(home: Path, folder: Path) -> Path:
    """The history file for a working folder, inside `<home>/history`."""
    real = os.fsencode(os.path.realpath(folder))
    return home / "history" / hashlib.sha256(real).hexdigest()[:16]


def _load(path: Path) -> tuple[str, ...]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError, UnicodeDecodeError:
        return ()
    entries: list[str] = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, str):
            entries.append(entry)
    return tuple(entries[-MAX_ENTRIES:])


class History:
    """Sent messages, oldest first, saved to a private file."""

    def __init__(self, path: Path, redactor: Redactor) -> None:
        self._path = path
        self._redactor = redactor
        self._entries = _load(path)
        self._place: int | None = None  # where Up and Down are, or None when not walking
        self._draft = ""

    @property
    def entries(self) -> tuple[str, ...]:
        """The saved messages, oldest first."""
        return self._entries

    def add(self, text: str) -> str | None:
        """Remembers a sent message; returns a warning if it could not be saved."""
        self._place = None
        if not text.strip():
            return None
        text = self._redactor.redact(text)[:MAX_CHARS]
        if self._entries and self._entries[-1] == text:
            return None
        self._entries = (*self._entries, text)[-MAX_ENTRIES:]
        return self._save()

    def _save(self) -> str | None:
        data = "".join(json.dumps(entry) + "\n" for entry in self._entries)
        temporary = self._path.with_name(self._path.name + ".tmp")
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
            os.replace(temporary, self._path)
        except OSError as error:
            return f"the history could not be saved in {self._path.parent}: {error.strerror}"
        return None

    def search(self, text: str, before: int | None = None) -> int | None:
        """The index of the newest message holding `text` (any case) older than `before`."""
        wanted = text.casefold()
        for index in range(len(self._entries) if before is None else before, 0, -1):
            if wanted in self._entries[index - 1].casefold():
                return index - 1
        return None

    def previous(self, draft: str) -> str:
        """Steps back to an older message, remembering `draft`; stays on the oldest."""
        if not self._entries:
            return draft
        if self._place is None:
            self._draft = draft
            self._place = len(self._entries)
        self._place = max(self._place - 1, 0)
        return self._entries[self._place]

    def next(self) -> str | None:
        """Steps forward; past the newest it gives back the draft. None if not walking."""
        if self._place is None:
            return None
        self._place += 1
        if self._place >= len(self._entries):
            self._place = None
            return self._draft
        return self._entries[self._place]
