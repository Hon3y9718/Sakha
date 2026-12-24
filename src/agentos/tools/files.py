"""The file tools: list a folder and read a file, inside the allowed folders."""

from __future__ import annotations

import os
import stat
import unicodedata
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BufferedReader
from os import DirEntry

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource
from agentos.tools.folders import AllowedFolders, Target

MAX_ENTRIES = 1000  # most entries `list_dir` shows
MAX_SCAN_BYTES = 64 * 1024 * 1024  # most of a file one ranged read scans to count its lines
_CHUNK = 64 * 1024  # most bytes taken from a line at once, so one huge line is not held whole


def path_of(args: JsonObject) -> str:
    path = args.get("path")
    if not isinstance(path, str):
        raise ToolError("path must be text")
    return path


def _schema(path_help: str, **extra: JsonObject) -> JsonObject:
    return {
        "type": "object",
        "properties": {"path": {"type": "string", "description": path_help}, **extra},
        "required": ["path"],
    }


class ListDirTool:
    """Lists the names and types in a folder."""

    name = "list_dir"
    description = (
        "List the files and folders in a folder: one line each, with its type "
        "(file, dir, symlink or other)."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders) -> None:
        self._folders = folders
        self.input_schema = _schema(
            "The folder to list. A relative path starts in the first allowed folder."
        )

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads inside the allowed folders."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"list the folder {args.get('path')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        with self._folders.resolve(path_of(args)) as target:
            found = visible_entries(target)
        lines = [f"{kind}\t{escaped(name)}" for name, kind in found[:MAX_ENTRIES]]
        if len(found) > MAX_ENTRIES:
            lines.append(f"... and {len(found) - MAX_ENTRIES} more")
        text = "\n".join(lines) or "(empty folder)"
        return ToolOutput(text, text)


class ReadFileTool:
    """Reads a text file."""

    name = "read_file"
    description = (
        "Read a UTF-8 text file. Binary files are refused unless allow_binary is true, "
        "which returns them as lossy text."
    )
    source: ToolSource = BuiltIn()

    def __init__(
        self, folders: AllowedFolders, max_read_bytes: int, max_scan_bytes: int = MAX_SCAN_BYTES
    ) -> None:
        self._folders = folders
        self._max = max_read_bytes
        self._scan = max_scan_bytes
        self.input_schema = _schema(
            "The file to read. A relative path starts in the first allowed folder.",
            allow_binary={"type": "boolean", "description": "Read a binary file as lossy text."},
            start_line={
                "type": "integer",
                "description": "Read from this line (the first is 1), to read a big file in parts.",
            },
            lines={
                "type": "integer",
                "description": "Read at most this many lines (from line 1 without start_line).",
            },
        )

    def assess(self, args: JsonObject) -> Risk:
        """Safe: it only reads inside the allowed folders."""
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return f"read the file {args.get('path')}"

    async def run(self, args: JsonObject) -> ToolOutput:
        path = path_of(args)
        allow_binary = args.get("allow_binary", False)
        if not isinstance(allow_binary, bool):
            raise ToolError("allow_binary must be true or false")
        start = _positive(args, "start_line")
        count = _positive(args, "lines")
        with self._folders.resolve(path) as target:
            if start is None and count is None:
                data = read_bytes(target, self._max)
                header = ""
                audit = f"read {len(data)} bytes from {target.path}"
            else:
                part = self._read_lines(target, start or 1, count)
                data, header = part.data, part.header
                audit = f"read {header.splitlines()[0]} from {target.path}"
        if not allow_binary and not _is_text(data):
            raise ToolError("the file is binary; pass allow_binary to read it as lossy text")
        return ToolOutput(header + data.decode("utf-8", errors="replace"), audit)

    def _read_lines(self, target: Target, start: int, count: int | None) -> _Part:
        """The lines from `start` that fit the read limit, streamed so a big file is not loaded."""
        end = start + count if count else None  # the first line not wanted
        out = bytearray()
        line = 0  # the line the stream is in
        mark = 0  # where that line starts in `out`
        at_start = True
        scanned = 0
        cut_at = 0  # the line the read limit stopped at, or 0
        complete = False  # whether the whole file was scanned
        with _regular(target) as (stream, _):
            while chunk := stream.readline(_CHUNK):
                scanned += len(chunk)
                if scanned > self._scan:
                    break
                if at_start:
                    line += 1
                    mark = len(out)
                at_start = chunk.endswith(b"\n")
                if line >= start and (end is None or line < end) and not cut_at:
                    out += chunk
                    if len(out) > self._max:
                        cut_at = line
                        del out[mark:]
            else:
                complete = True
        if complete and line < start:
            raise ToolError(f"start_line {start} is past the end: the file has {line} lines")
        if not complete and not at_start:
            del out[mark:]  # the scan stopped inside a line
        if not out:
            if cut_at:
                raise ToolError(f"line {start} is longer than the read limit of {self._max} bytes")
            raise ToolError(f"the file is too long to scan to line {start}")
        last = start + out.count(b"\n") + (not out.endswith(b"\n")) - 1
        total = f"{line}" if complete else f"at least {line}"
        note = f" (stopped at the read limit; continue at start_line {last + 1})" if cut_at else ""
        return _Part(bytes(out), f"lines {start}-{last} of {total}{note}\n")


@dataclass(frozen=True)
class _Part:
    data: bytes
    header: str


def _positive(args: JsonObject, name: str) -> int | None:
    value = args.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ToolError(f"{name} must be a whole number of at least 1")
    return value


@contextmanager
def _regular(target: Target) -> Generator[tuple[BufferedReader, int]]:
    """The open stream and size of the regular file `target`; a `ToolError` if it is not one."""
    # O_NONBLOCK so that opening a named pipe returns at once; it is refused below.
    fd = target.open(os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("only regular files can be read")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream, info.st_size
    finally:
        os.close(fd)


def read_bytes(target: Target, limit: int) -> bytes:
    """The bytes of the regular file `target`, or a `ToolError` if it is not one or is too big."""
    with _regular(target) as (stream, size):
        if size > limit:
            raise ToolError(f"the file is {size} bytes, over the limit of {limit}")
        data = stream.read(limit + 1)  # the file may have grown since fstat
    if len(data) > limit:
        raise ToolError(f"the file is over the limit of {limit} bytes")
    return data


def visible_entries(target: Target) -> list[tuple[str, str]]:
    """The (name, type) of each unprotected entry of the folder `target`, in name order."""
    fd = target.open(os.O_RDONLY | os.O_DIRECTORY)
    try:
        with os.scandir(fd) as entries:
            return sorted((e.name, _kind(e)) for e in entries if not target.hides(e.name))
    except OSError:
        raise ToolError("the folder could not be listed") from None
    finally:
        os.close(fd)


def _kind(entry: DirEntry[str]) -> str:
    if entry.is_symlink():
        return "symlink"
    if entry.is_dir(follow_symlinks=False):
        return "dir"
    return "file" if entry.is_file(follow_symlinks=False) else "other"


def escaped(name: str) -> str:
    """The name with control characters and undecodable bytes written out, so it is one line."""
    return "".join(
        f"\\u{ord(char):04x}" if unicodedata.category(char) in ("Cc", "Cs") else char
        for char in name
    )


def _is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\0" not in data


def read_head(target: Target, limit: int) -> bytes:
    """Up to the first `limit` bytes of the regular file `target`; `ToolError` if it is not one."""
    with _regular(target) as (stream, _):
        return stream.read(limit)
