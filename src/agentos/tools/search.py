"""The search tools: find files by name and find text in them, inside the allowed folders."""

from __future__ import annotations

import glob as patterns
import os
import re
import stat
import unicodedata
from collections.abc import Iterator

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource
from agentos.tools.files import escaped
from agentos.tools.folders import DIR_FLAGS, AllowedFolders, Target

MAX_FILES = 200  # most names `glob` gives
MAX_MATCHES = 100  # most lines `search` gives
MAX_LINE_CHARS = 300
MAX_ENTRIES = 20_000  # most entries one call looks at
MAX_DEPTH = 30
MAX_PATTERN_CHARS = 200
MAX_DEEP_STARS = 3  # `**` may appear this often in a pattern


def _text_argument(args: JsonObject, name: str, default: str | None = None) -> str:
    value = args.get(name, default)
    if not isinstance(value, str) or not value:
        raise ToolError(f"{name} must be text and not empty")
    return value


def _compile(pattern: str) -> re.Pattern[str]:
    """A name pattern (`*`, `**`, `?`, `[ab]`) as a matcher for paths below a folder."""
    if len(pattern) > MAX_PATTERN_CHARS or pattern.count("**") > MAX_DEEP_STARS:
        raise ToolError("the pattern is too long or has too many **")
    if (
        pattern.startswith("/")
        or ".." in pattern.split("/")
        or any(unicodedata.category(char) == "Cc" for char in pattern)
    ):
        raise ToolError("the pattern must be relative, with no '..' and no control characters")
    return re.compile(patterns.translate(pattern, recursive=True, include_hidden=True))


class _Walk:
    """The files below an open folder, depth first in name order. Follows no symlink."""

    def __init__(self, target: Target, folder_fd: int) -> None:
        self._target = target
        self._fd = folder_fd
        self.entries = 0
        self.cut_short = False

    def files(self) -> Iterator[tuple[tuple[str, ...], int, str]]:
        """Each file as (names from the folder, the handle of its folder, its name)."""
        return self._below(self._fd, (), 0)

    def _below(
        self, fd: int, prefix: tuple[str, ...], depth: int
    ) -> Iterator[tuple[tuple[str, ...], int, str]]:
        try:
            with os.scandir(fd) as scan:
                found = sorted(
                    (e.name, e.is_dir(follow_symlinks=False), e.is_file(follow_symlinks=False))
                    for e in scan
                )
        except OSError:
            return
        for name, is_dir, is_file in found:
            parts = (*prefix, name)
            if not (is_dir or is_file) or self._target.hides_below(parts):
                continue
            self.entries += 1
            if self.entries > MAX_ENTRIES:
                self.cut_short = True
                return
            if is_file:
                yield parts, fd, name
            elif depth < MAX_DEPTH:
                try:
                    child = os.open(name, DIR_FLAGS, dir_fd=fd)
                except OSError:
                    continue
                try:
                    yield from self._below(child, parts, depth + 1)
                finally:
                    os.close(child)


def _path_of(args: JsonObject) -> str:
    path = args.get("path", ".")
    if not isinstance(path, str):
        raise ToolError("path must be text")
    return path


def _cut_note(walk: _Walk) -> list[str]:
    return [f"(stopped after looking at {MAX_ENTRIES} entries)"] if walk.cut_short else []


class GlobTool:
    """Lists the files whose names match a pattern."""

    name = "glob"
    description = (
        "List the files whose path below a folder matches a pattern such as **/*.py "
        "(* is any characters within a name, ** is any folders). Sorted; at most 200 names."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders) -> None:
        self._folders = folders
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "The pattern, such as **/*.py."},
                "path": {
                    "type": "string",
                    "description": "The folder to look in. Default: the first allowed folder.",
                },
            },
            "required": ["pattern"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads names inside the allowed folders."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"find files matching {args.get('pattern')} in {args.get('path', '.')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        matcher = _compile(_text_argument(args, "pattern"))
        with self._folders.resolve(_path_of(args)) as target:
            fd = target.open(os.O_RDONLY | os.O_DIRECTORY)
            try:
                walk = _Walk(target, fd)
                names: list[str] = []
                total = 0
                for parts, _, _ in walk.files():
                    path = "/".join(parts)
                    if matcher.match(path):
                        total += 1
                        if total <= MAX_FILES:
                            names.append(escaped(path))
            finally:
                os.close(fd)
        lines = names or ["(no matches)"]
        if total > MAX_FILES:
            lines.append(f"... and {total - MAX_FILES} more")
        text = "\n".join([*lines, *_cut_note(walk)])
        return ToolOutput(text, f"listed {total} files in {target.path}", f"Found {total} files")


def _read_text(folder_fd: int, name: str, limit: int) -> str | None:
    """The file's text, or None if it is not a regular UTF-8 text file within the limit."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(name, flags, dir_fd=folder_fd)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)  # the file may have grown since fstat
    finally:
        os.close(fd)
    if len(data) > limit or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class SearchTool:
    """Finds the lines that contain some literal text."""

    name = "search"
    description = (
        "Find lines containing some text, exactly as typed (not a pattern), in the files of a "
        "folder or in one file. Gives path:line: text, at most 100 matches. For a pattern, "
        "use grep through the shell."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders, max_read_bytes: int) -> None:
        self._folders = folders
        self._max = max_read_bytes
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The text to find, on one line."},
                "path": {
                    "type": "string",
                    "description": "A folder or file. Default: the first allowed folder.",
                },
                "glob": {
                    "type": "string",
                    "description": "Only search files matching this pattern. Default: **/*.",
                },
                "ignore_case": {"type": "boolean", "description": "Ignore capital letters."},
            },
            "required": ["text"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads inside the allowed folders."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"search for {args.get('text')!r} in {args.get('path', '.')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        needle = _text_argument(args, "text")
        if "\n" in needle or "\r" in needle:
            raise ToolError("text must be on one line")
        matcher = _compile(_text_argument(args, "glob", "**/*"))
        ignore_case = args.get("ignore_case", False)
        if not isinstance(ignore_case, bool):
            raise ToolError("ignore_case must be true or false")
        if ignore_case:
            needle = needle.casefold()
        lines: list[str] = []
        searched = 0
        stopped = False
        notes: list[str] = []
        with self._folders.resolve(_path_of(args)) as target:
            fd = target.open(os.O_RDONLY | os.O_NONBLOCK)
            try:
                kind = os.fstat(fd).st_mode
                if stat.S_ISDIR(kind):
                    walk = _Walk(target, fd)
                    files = (item for item in walk.files() if matcher.match("/".join(item[0])))
                elif stat.S_ISREG(kind):
                    walk = None
                    files = iter([((target.name,), target.parent_fd, target.name)])
                else:
                    raise ToolError("only a folder or a regular file can be searched")
                for parts, folder_fd, name in files:
                    text = _read_text(folder_fd, name, self._max)
                    if text is None:
                        continue
                    searched += 1
                    path = escaped("/".join(parts))
                    for number, line in enumerate(text.split("\n"), 1):
                        if needle not in (line.casefold() if ignore_case else line):
                            continue
                        if len(lines) == MAX_MATCHES:
                            stopped = True
                            break
                        cut = "..." if len(line) > MAX_LINE_CHARS else ""
                        lines.append(f"{path}:{number}: {escaped(line[:MAX_LINE_CHARS])}{cut}")
                    if stopped:
                        break
                if walk is not None:
                    notes = _cut_note(walk)
            finally:
                os.close(fd)
        if stopped:
            notes.insert(0, f"... stopped after {MAX_MATCHES} matches")
        text = "\n".join([*(lines or ["(no matches)"]), *notes])
        return ToolOutput(
            text,
            f"searched {searched} files in {target.path}: {len(lines)} matches",
            f"Found {len(lines)} matches",
        )
