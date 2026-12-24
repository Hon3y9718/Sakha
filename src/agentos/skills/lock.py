"""`skills.lock`: which skills the user installed, from where, and what they hashed to."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    StringConstraints,
    ValidationError,
    field_validator,
)

from agentos.core.config import SkillName
from agentos.skills.skill import is_plain

LOCK_NAME = "skills.lock"


class LockError(Exception):
    """The lock file cannot be read or written. The message never repeats its content."""


def _plain(text: str) -> str:
    if not is_plain(text):
        raise ValueError("must not contain control or hiding characters")
    return text


class LockEntry(BaseModel):
    """One installed skill. `installed_at` is milliseconds since the unix epoch."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    name: SkillName
    source: Annotated[str, AfterValidator(_plain)]
    commit: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40,64}$")] | None
    hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    enabled: bool
    installed_at: int


class _LockFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    skills: tuple[LockEntry, ...]

    @field_validator("skills")
    @classmethod
    def _unique(cls, value: tuple[LockEntry, ...]) -> tuple[LockEntry, ...]:
        if len({entry.name for entry in value}) != len(value):
            raise ValueError("a skill is listed twice")
        return value


def read_lock(home: Path) -> tuple[LockEntry, ...]:
    """The entries in `home/skills.lock`, none if there is no file; `LockError` if it is damaged."""
    path = home / LOCK_NAME
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise LockError(f"cannot read {path}: {error.strerror}") from None
    try:
        return _LockFile.model_validate_json(raw).skills
    except ValidationError as error:
        places = "; ".join(_dotted(problem["loc"]) or "file" for problem in error.errors())
        raise LockError(f"{path} is damaged ({places}); fix or remove it") from None


def write_lock(home: Path, entries: Sequence[LockEntry]) -> None:
    """Replaces the lock file with `entries` (mode 0600), all or nothing."""
    path = home / LOCK_NAME
    text = _LockFile(skills=tuple(sorted(entries, key=lambda entry: entry.name))).model_dump_json(
        indent=2
    )
    temporary: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=f"{LOCK_NAME}.", dir=home)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except OSError as error:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
        raise LockError(f"cannot write {path}: {error.strerror}") from None


def _dotted(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location)
