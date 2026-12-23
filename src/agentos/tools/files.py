"""The file tools: list a folder and read a file, inside the allowed folders."""

from __future__ import annotations

import os
import stat
import unicodedata
from os import DirEntry

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Safe, ToolError, ToolOutput, ToolSource
from agentos.tools.folders import AllowedFolders, Target

MAX_ENTRIES = 1000  # most entries `list_dir` shows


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
            fd = target.open(os.O_RDONLY | os.O_DIRECTORY)
            try:
                with os.scandir(fd) as entries:
                    found = sorted((e.name, _kind(e)) for e in entries if not target.hides(e.name))
            except OSError:
                raise ToolError("the folder could not be listed") from None
            finally:
                os.close(fd)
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

    def __init__(self, folders: AllowedFolders, max_read_bytes: int) -> None:
        self._folders = folders
        self._max = max_read_bytes
        self.input_schema = _schema(
            "The file to read. A relative path starts in the first allowed folder.",
            allow_binary={"type": "boolean", "description": "Read a binary file as lossy text."},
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
        with self._folders.resolve(path) as target:
            data = read_bytes(target, self._max)
        if not allow_binary and not _is_text(data):
            raise ToolError("the file is binary; pass allow_binary to read it as lossy text")
        return ToolOutput(
            data.decode("utf-8", errors="replace"), f"read {len(data)} bytes from {target.path}"
        )


def read_bytes(target: Target, limit: int) -> bytes:
    """The bytes of the regular file `target`, or a `ToolError` if it is not one or is too big."""
    # O_NONBLOCK so that opening a named pipe returns at once; it is refused below.
    fd = target.open(os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("only regular files can be read")
        if info.st_size > limit:
            raise ToolError(f"the file is {info.st_size} bytes, over the limit of {limit}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)  # the file may have grown since fstat
    finally:
        os.close(fd)
    if len(data) > limit:
        raise ToolError(f"the file is over the limit of {limit} bytes")
    return data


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
