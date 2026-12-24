"""Skill drafts the agent proposes: inert files in `home/skill-drafts`, never offered."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from agentos.core.config import SKILL_NAME_PATTERN
from agentos.core.escape import strip_hiding
from agentos.skills.checks import CheckedSkill, CheckError, check
from agentos.skills.skill import SkillError, parse_skill
from agentos.tools.writes import Trash

MAX_DRAFTS = 20
MAX_DRAFT_BYTES = 64 * 1024
_FILE = "SKILL.md"


class DraftError(Exception):
    """A draft was refused or could not be read or changed. The message says why."""


def drafts_dir(home: Path) -> Path:
    """Where drafts live: `home/skill-drafts`."""
    return home / "skill-drafts"


def _quote(value: str) -> str:
    """A double-quoted YAML scalar; line separators stay escaped so they are not folded away."""
    quoted = json.dumps(value, ensure_ascii=False)
    return quoted.replace("\x85", "\\x85").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def save_draft(home: Path, name: str, description: str, body: str) -> None:
    """Writes `skill-drafts/<name>/SKILL.md`, replacing a draft of the same name.

    Raises `DraftError` if the result is not a valid skill, is over 64 KiB, would be the
    21st draft, or a symbolic link is in the way. Nothing else on disk is touched.
    """
    quoted_name = _quote(name)
    quoted_description = _quote(description)
    text = f"---\nname: {quoted_name}\ndescription: {quoted_description}\n---\n{body}"
    try:
        parse_skill(text, name)
    except SkillError as error:
        raise DraftError(str(error)) from None
    if strip_hiding(body.replace("\n", "").replace("\t", ""))[1]:
        raise DraftError("body: must not contain control or hiding characters")
    data = text.encode("utf-8", "strict")
    if len(data) > MAX_DRAFT_BYTES:
        raise DraftError("the draft is longer than 64 KiB")
    root = drafts_dir(home)
    folder = root / name
    temporary: str | None = None
    try:
        if root.is_symlink() or folder.is_symlink():
            raise DraftError("the drafts folder contains a symbolic link")
        root.mkdir(mode=0o700, exist_ok=True)
        if not folder.exists() and len(list_drafts(home)) >= MAX_DRAFTS:
            raise DraftError(f"there are already {MAX_DRAFTS} drafts; remove one first")
        folder.mkdir(mode=0o700, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".draft-", dir=folder)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temporary, folder / _FILE)
    except OSError as error:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
        raise DraftError(f"cannot write the draft: {error.strerror}") from None


def list_drafts(home: Path) -> tuple[str, ...]:
    """The names of the drafts, in order."""
    try:
        children = sorted(drafts_dir(home).iterdir())
    except OSError:
        return ()
    return tuple(
        child.name
        for child in children
        if re.fullmatch(SKILL_NAME_PATTERN, child.name)
        and child.is_dir()
        and not child.is_symlink()
    )


def read_draft(home: Path, name: str) -> CheckedSkill:
    """The draft, checked as any skill is. It is read from disk, so the user's edits show."""
    try:
        return check(_folder(home, name))
    except CheckError as error:
        raise DraftError(str(error)) from None


def remove_draft(home: Path, name: str, trash: Trash) -> None:
    """Moves the draft's folder to the Trash."""
    folder = _folder(home, name)
    try:
        trash(str(folder))
    except Exception:  # noqa: BLE001 - whatever the Trash raises, nothing was changed
        raise DraftError(f"could not move {name} to the Trash; nothing was changed") from None


def _folder(home: Path, name: str) -> Path:
    if name not in list_drafts(home):
        raise DraftError(f"there is no draft named {name}")
    return drafts_dir(home) / name
