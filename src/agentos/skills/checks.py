"""The check every skill source passes before anything is kept (docs/PLAN.md, CHAT 3 and 4)."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from agentos.core.escape import escape_for_display
from agentos.skills.skill import Skill, SkillError, is_plain, parse_skill

MAX_FILES = 100
MAX_FOLDERS = 100
MAX_BYTES = 1024 * 1024


class CheckError(Exception):
    """A skill source is not acceptable. The message names the first problem."""


class Kind(Enum):
    """What an archive or folder entry is; only files and folders are accepted."""

    FILE = "file"
    DIR = "dir"
    OTHER = "other"


@dataclass(frozen=True)
class Entry:
    """One thing in a source. A file's `read(limit)` returns at most `limit` bytes of it."""

    name: str
    kind: Kind
    executable: bool = False
    read: Callable[[int], bytes] | None = None


@dataclass(frozen=True)
class SkillFile:
    """A file to keep. `script` is true for an executable bit or a `#!` first line."""

    path: str
    data: bytes
    script: bool


@dataclass(frozen=True)
class CheckedSkill:
    """A source that passed the check: its files, their hash and the parsed `SKILL.md`."""

    skill: Skill
    files: tuple[SkillFile, ...]
    hash: str


def content_hash(files: Iterable[tuple[str, bytes]]) -> str:
    """The sha256 (hex) of every file's path and bytes in path order, length-prefixed."""
    digest = hashlib.sha256()
    for path, data in sorted(files):
        encoded = path.encode()
        for part in (encoded, data):
            digest.update(len(part).to_bytes(8))
            digest.update(part)
    return digest.hexdigest()


def check_entries(entries: Iterable[Entry], folder_name: str) -> CheckedSkill:
    """Applies the rules of CHAT 3 to `entries`, stopping at the first problem or the size cap."""
    files: list[SkillFile] = []
    names: set[str] = set()  # folded names of files
    folders: set[str] = set()  # folded names of folders, listed or holding a file
    folder_count = 0
    total = 0
    for entry in entries:
        shown = escape_for_display(entry.name)
        _check_name(entry.name, shown)
        if entry.kind is Kind.OTHER:
            raise CheckError(f"{shown}: only regular files and folders are allowed")
        folded = unicodedata.normalize("NFC", entry.name).casefold()
        above = [folded.rsplit("/", i)[0] for i in range(1, folded.count("/") + 1)]
        if entry.kind is Kind.DIR:
            folder_count += 1
            if folder_count > MAX_FOLDERS:
                raise CheckError(f"more than {MAX_FOLDERS} folders")
            clash = folded in names
            folders.update([folded, *above])
        else:
            if len(files) >= MAX_FILES:
                raise CheckError(f"more than {MAX_FILES} files")
            clash = folded in names or folded in folders or any(p in names for p in above)
            names.add(folded)
            folders.update(above)
            assert entry.read is not None  # only files are read, and they always have a reader
            data = entry.read(MAX_BYTES - total + 1)
            total += len(data)
            if total > MAX_BYTES:
                raise CheckError("more than 1 MiB unpacked")
            files.append(SkillFile(entry.name, data, entry.executable or data.startswith(b"#!")))
        if clash:
            raise CheckError(f"{shown} is the same as another name when case is ignored")
    return _checked(sorted(files, key=lambda file: file.path), folder_name)


def _check_name(name: str, shown: str) -> None:
    if not is_plain(name):
        raise CheckError(f"{shown}: a name must not contain control or hiding characters")
    parts = name.split("/")
    if "\\" in name or _DRIVE.match(name) or set(parts) & _UNSAFE_PARTS:
        raise CheckError(f"{shown}: unsafe path (absolute, empty, or leaving the folder)")


def _checked(files: list[SkillFile], folder_name: str) -> CheckedSkill:
    manifest = next((file for file in files if file.path == "SKILL.md"), None)
    if manifest is None:
        raise CheckError("there is no SKILL.md at the top of the skill")
    try:
        skill = parse_skill(manifest.data.decode(), folder_name)
    except UnicodeDecodeError:
        raise CheckError("SKILL.md is not valid UTF-8 text") from None
    except SkillError as error:
        raise CheckError(f"SKILL.md: {error}") from None
    return CheckedSkill(skill, tuple(files), content_hash((f.path, f.data) for f in files))


def check(source: Path) -> CheckedSkill:
    """Checks a skill folder or a `.zip`; the folder's (or the zip's) name is the skill's name."""
    try:
        mode = source.lstat().st_mode
        if stat.S_ISDIR(mode):
            return check_entries(_folder_entries(source, ""), source.name)
        if stat.S_ISREG(mode) and source.suffix == ".zip":
            with zipfile.ZipFile(source) as archive:
                return check_entries(_zip_entries(archive), source.stem)
    except _UNREADABLE as error:
        raise CheckError(f"cannot read the skill: {type(error).__name__}") from None
    if stat.S_ISLNK(mode):
        raise CheckError("only regular files and folders are allowed, not a link")
    raise CheckError("a skill must be a folder or a .zip file")


_DRIVE = re.compile(r"[A-Za-z]:")
_UNSAFE_PARTS = {"", ".", ".."}
_UNREADABLE = (
    OSError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    RuntimeError,  # an encrypted zip
    NotImplementedError,  # a zip packed in a way Python cannot read
)


def _folder_entries(directory: Path, prefix: str) -> Iterator[Entry]:
    with os.scandir(directory) as listing:
        children = sorted(listing, key=lambda child: child.name)
    for child in children:
        info = child.stat(follow_symlinks=False)
        name = prefix + child.name
        if stat.S_ISDIR(info.st_mode):
            yield Entry(name, Kind.DIR)
            yield from _folder_entries(Path(child.path), f"{name}/")
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            yield Entry(name, Kind.FILE, bool(info.st_mode & 0o111), _file_reader(child.path))
        else:
            yield Entry(name, Kind.OTHER)


def _file_reader(path: str) -> Callable[[int], bytes]:
    def read(limit: int) -> bytes:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            return stream.read(limit)

    return read


def _zip_entries(archive: zipfile.ZipFile) -> Iterator[Entry]:
    for info in archive.infolist():
        mode = info.external_attr >> 16
        name = info.filename
        if info.is_dir() or stat.S_ISDIR(mode):
            kind = Kind.DIR
        elif stat.S_IFMT(mode) in (0, stat.S_IFREG):  # no type bits: made without unix modes
            kind = Kind.FILE
        else:
            kind = Kind.OTHER
        yield Entry(name.removesuffix("/"), kind, bool(mode & 0o111), _zip_reader(archive, info))


def _zip_reader(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> Callable[[int], bytes]:
    def read(limit: int) -> bytes:
        with archive.open(info) as stream:
            return stream.read(limit)

    return read
