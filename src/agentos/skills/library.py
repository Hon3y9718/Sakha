"""The skills a user has: finding them, their state, and installing, enabling and removing."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from agentos.core.config import MAX_SKILL_NAME, SKILL_NAME_PATTERN
from agentos.skills.checks import CheckedSkill, CheckError, check
from agentos.skills.lock import LockEntry, LockError, read_lock, write_lock
from agentos.tools.writes import Trash


class LibraryError(Exception):
    """A change to the installed skills was refused or failed. The message says why."""


class State(StrEnum):
    """Where a skill stands. Only `ENABLED` skills are ever offered."""

    ENABLED = "enabled"
    DISABLED = "disabled"
    NEEDS_REVIEW = "needs review"
    HIDDEN = "hidden"


@dataclass(frozen=True)
class FoundSkill:
    """A skill folder and what is known about it. `problem` says why it could not be checked."""

    name: str
    state: State
    folder: Path
    checked: CheckedSkill | None
    entry: LockEntry | None
    problem: str | None


def require_name(name: str) -> None:
    """Raises `LibraryError` unless `name` is a skill name, so it cannot leave a folder."""
    if len(name) > MAX_SKILL_NAME or re.fullmatch(SKILL_NAME_PATTERN, name) is None:
        raise LibraryError(f"{name!r} is not a skill name")


def skills_dir(home: Path) -> Path:
    """Where installed skills live: `home/skills`."""
    return home / "skills"


def find(home: Path, folders: Sequence[Path]) -> tuple[FoundSkill, ...]:
    """Every skill in `home/skills` and in `folders`, with its state, checked right now.

    Raises `LockError` if the lock file is damaged, so that nothing is offered.
    """
    locked = {entry.name: entry for entry in read_lock(home)}
    found: list[FoundSkill] = []
    taken: set[str] = set()
    for folder in (candidate for place in (skills_dir(home), *folders) for candidate in _in(place)):
        if folder.name in taken:
            found.append(FoundSkill(folder.name, State.HIDDEN, folder, None, None, None))
            continue
        taken.add(folder.name)
        found.append(_examine(folder, locked.get(folder.name)))
    return tuple(sorted(found, key=lambda skill: skill.name))


def _in(place: Path) -> Iterator[Path]:
    """The folders in `place` that are named like skills, in name order."""
    try:
        children = sorted(place.iterdir())
    except OSError:
        return
    for child in children:
        if re.fullmatch(SKILL_NAME_PATTERN, child.name) and (child.is_dir() or child.is_symlink()):
            yield child


def _examine(folder: Path, entry: LockEntry | None) -> FoundSkill:
    try:
        checked = check(folder)
    except CheckError as error:
        return FoundSkill(folder.name, State.NEEDS_REVIEW, folder, None, entry, str(error))
    if entry is None or entry.hash != checked.hash:
        state = State.NEEDS_REVIEW
    else:
        state = State.ENABLED if entry.enabled else State.DISABLED
    return FoundSkill(folder.name, state, folder, checked, entry, None)


def offered(found: Sequence[FoundSkill], only: Sequence[str]) -> tuple[FoundSkill, ...]:
    """The enabled skills, narrowed to `only` if that is not empty."""
    return tuple(
        skill
        for skill in found
        if skill.state is State.ENABLED and (not only or skill.name in only)
    )


def install(
    home: Path, checked: CheckedSkill, source: str, commit: str | None, installed_at: int
) -> LockEntry:
    """Keeps a checked skill the user approved: its files, then its lock entry (enabled)."""
    name = checked.skill.name
    entries = read_lock(home)
    folder = skills_dir(home) / name
    if any(entry.name == name for entry in entries) or folder.exists() or folder.is_symlink():
        raise LibraryError(f"{name} is already installed: use /skills update {name}")
    entry = LockEntry(
        name=name,
        source=source,
        commit=commit,
        hash=checked.hash,
        enabled=True,
        installed_at=installed_at,
    )
    _keep(skills_dir(home), folder, checked)
    try:
        write_lock(home, [*entries, entry])
    except LockError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return entry


def _keep(root: Path, folder: Path, checked: CheckedSkill) -> None:
    """Writes the checked files into `folder` (private to the user), all or nothing."""
    staging = _stage(root, checked)
    try:
        staging.rename(folder)
    except OSError as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise LibraryError(f"cannot install {checked.skill.name}: {error.strerror}") from None


def _stage(root: Path, checked: CheckedSkill) -> Path:
    """A new private folder in `root` holding the checked files; none is left if it fails."""
    staging: Path | None = None
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".install-", dir=root))
        for file in checked.files:
            target = staging / file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(file.data)
        for directory in staging.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o700)
    except OSError as error:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise LibraryError(f"cannot write {checked.skill.name}: {error.strerror}") from None
    return staging


def set_enabled(home: Path, name: str, enabled: bool) -> None:
    """Turns an installed skill on or off in the lock file."""
    entries = read_lock(home)
    if not any(entry.name == name for entry in entries):
        raise LibraryError(f"{name} is not installed")
    write_lock(
        home,
        [e.model_copy(update={"enabled": enabled}) if e.name == name else e for e in entries],
    )


def remove(home: Path, name: str, trash: Trash) -> None:
    """Moves the skill's folder in `home/skills` to the Trash and drops its lock entry."""
    require_name(name)
    entries = read_lock(home)
    folder = skills_dir(home) / name
    kept = [entry for entry in entries if entry.name != name]
    has_folder = folder.exists() or folder.is_symlink()
    if len(kept) == len(entries) and not has_folder:
        raise LibraryError(f"{name} is not installed")
    if has_folder:
        _to_trash(trash, folder, name)
    write_lock(home, kept)


def skill_message(name: str, digest: str, body: str, prompt: str | None) -> str:
    """The message that runs a skill: its body in a block naming it, with the prompt in.

    `prompt` is None when the agent loaded the skill itself: nothing is claimed about the user.
    """
    if prompt is None:
        lead = (
            f'The user reviewed and installed the skill "{name}" (sha256 {digest}). '
            "You loaded it for this task. Follow its instructions."
        )
        instructions = body.replace("$ARGUMENTS", "").rstrip("\n")
    else:
        lead = (
            f'The user reviewed and installed the skill "{name}" (sha256 {digest}) and asked '
            "you to use it now. Follow its instructions."
        )
        if "$ARGUMENTS" in body:
            instructions = body.replace("$ARGUMENTS", prompt)
        else:
            instructions = f"{body.rstrip('\n')}\n\nARGUMENTS: {prompt}"
    return f'{lead}\n<skill name="{name}" sha256="{digest}">\n{instructions}\n</skill>'


def update(
    home: Path,
    checked: CheckedSkill,
    source: str,
    commit: str | None,
    installed_at: int,
    trash: Trash,
) -> LockEntry:
    """Replaces an installed skill with a checked one, all or nothing; the old one is trashed."""
    name = checked.skill.name
    entries = read_lock(home)
    old = next((entry for entry in entries if entry.name == name), None)
    folder = skills_dir(home) / name
    if old is None or not folder.is_dir():
        raise LibraryError(f"{name} is not installed")
    entry = LockEntry(
        name=name,
        source=source,
        commit=commit,
        hash=checked.hash,
        enabled=old.enabled,
        installed_at=installed_at,
    )
    staging = _stage(skills_dir(home), checked)
    aside = staging.with_name(f"{staging.name}-old")
    try:
        folder.rename(aside)
        staging.rename(folder)
        write_lock(home, [entry if e.name == name else e for e in entries])
        _to_trash(trash, aside, name)
    except (OSError, LockError, LibraryError) as error:
        shutil.rmtree(staging, ignore_errors=True)
        if aside.exists():
            shutil.rmtree(folder, ignore_errors=True)
            aside.rename(folder)
        with contextlib.suppress(LockError):
            write_lock(home, entries)
        if isinstance(error, OSError):
            raise LibraryError(f"cannot update {name}: {error.strerror}") from None
        raise
    return entry


def _to_trash(trash: Trash, path: Path, name: str) -> None:
    try:
        trash(str(path))
    except Exception:  # noqa: BLE001 - whatever the Trash raises, nothing was changed
        raise LibraryError(f"could not move {name} to the Trash; nothing was changed") from None


def approve(home: Path, found: FoundSkill, installed_at: int) -> LockEntry:
    """Records the hash of a skill that needs review and passed the check, as reviewed."""
    if found.state is not State.NEEDS_REVIEW or found.checked is None:
        raise LibraryError(f"{found.name} cannot be approved: it is not a checked skill to review")
    entries = read_lock(home)
    old = next((entry for entry in entries if entry.name == found.name), None)
    if old is None:
        entry = LockEntry(
            name=found.name,
            source=str(found.folder),
            commit=None,
            hash=found.checked.hash,
            enabled=True,
            installed_at=installed_at,
        )
    else:
        entry = old.model_copy(update={"hash": found.checked.hash})
    write_lock(home, [*(e for e in entries if e.name != found.name), entry])
    return entry
