"""The file tools that change files: write and delete."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
import uuid
from collections.abc import Callable

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import BuiltIn, Risk, Risky, Safe, ToolError, ToolOutput, ToolSource
from agentos.tools.files import escaped, path_of, read_bytes
from agentos.tools.folders import DIR_FLAGS, AllowedFolders, Target, why_refused

QUARANTINE = ".agentos-quarantine"
PREVIEW_CHARS = 200  # how much of the new text the approval prompt shows
EDIT_PREVIEW_LINES = 20  # how many removed and how many added lines an edit approval shows
EDIT_PREVIEW_WIDTH = 200
MAX_RANGES = 20  # how many touched line ranges the result lists
type Trash = Callable[[str], None]


def quarantine(target: Target) -> str:
    """Moves the target's file into a fresh `.agentos-quarantine` folder; returns where it now is.

    The rename never follows a symlink, so a link swapped in for the file is moved as a link.
    """
    unique = uuid.uuid7().hex
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(QUARANTINE, 0o700, dir_fd=target.root_fd)
        quarantine_fd = os.open(QUARANTINE, DIR_FLAGS, dir_fd=target.root_fd)
        try:
            os.mkdir(unique, 0o700, dir_fd=quarantine_fd)
            folder_fd = os.open(unique, DIR_FLAGS, dir_fd=quarantine_fd)
            try:
                os.rename(
                    target.name, target.name, src_dir_fd=target.parent_fd, dst_dir_fd=folder_fd
                )
            except OSError:
                os.rmdir(unique, dir_fd=quarantine_fd)
                raise
            finally:
                os.close(folder_fd)
        finally:
            os.close(quarantine_fd)
    except OSError:
        raise ToolError("the file could not be moved to quarantine; nothing was deleted") from None
    return f"{target.root_path}/{QUARANTINE}/{unique}/{target.name}"


def _where(folders: AllowedFolders, args: JsonObject) -> str:
    """The absolute path a call means, or what the model typed if that path is not allowed."""
    raw = args.get("path")
    if not isinstance(raw, str):
        return str(raw)
    try:
        with folders.resolve(raw) as target:
            return target.path
    except ToolError:
        return raw


def _write_new(parent_fd: int, name: str, data: bytes, mode: int) -> None:
    """Creates `name`, which must not exist, with the bytes and mode. Follows no symlink."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(name, flags, 0o600, dir_fd=parent_fd)
    except OSError as error:
        raise ToolError(why_refused(error)) from None
    try:
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
        os.fchmod(fd, mode)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(name, dir_fd=parent_fd)
        raise ToolError("the file could not be written") from None
    finally:
        os.close(fd)


def _replace(target: Target, data: bytes) -> None:
    """Writes the bytes to a temporary file and renames it over the old file, keeping its mode."""
    mode = 0o600
    try:
        old = os.lstat(target.name, dir_fd=target.parent_fd)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise ToolError(why_refused(error)) from None
    else:
        if not stat.S_ISREG(old.st_mode):
            raise ToolError("only a regular file can be replaced")
        mode = stat.S_IMODE(old.st_mode)
    temporary = f".agentos-tmp-{uuid.uuid7().hex}"
    _write_new(target.parent_fd, temporary, data, mode)
    try:
        os.rename(temporary, target.name, src_dir_fd=target.parent_fd, dst_dir_fd=target.parent_fd)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temporary, dir_fd=target.parent_fd)
        raise ToolError("the file could not be replaced; it was left as it was") from None


class WriteFileTool:
    """Writes a text file: a new one freely, an existing one only with approval."""

    name = "write_file"
    description = (
        "Write a text file in a folder that already exists. It fails if the file exists; "
        "set overwrite to replace it, which asks the user first."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders) -> None:
        self._folders = folders
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "The file to write. A relative path starts in the first "
                    "allowed folder.",
                },
                "content": {"type": "string", "description": "The text to write."},
                "overwrite": {
                    "type": "boolean",
                    "description": "Replace the file if it exists. The user is asked first.",
                },
            },
            "required": ["path", "content"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Safe unless `overwrite` is set (to anything but false), decided from the call alone."""
        if args.get("overwrite", False) is False:
            return Safe()
        return Risky(f"overwrite {args.get('path')}")

    def describe(self, args: JsonObject) -> str:
        content = args.get("content")
        text = content if isinstance(content, str) else ""
        verb = "overwrite" if args.get("overwrite", False) is not False else "create"
        shown = json.dumps(text[:PREVIEW_CHARS], ensure_ascii=False)
        more = "..." if len(text) > PREVIEW_CHARS else ""
        size = len(text.encode("utf-8", errors="replace"))
        return f"{verb} {_where(self._folders, args)} with {size} bytes: {shown}{more}"

    async def run(self, args: JsonObject) -> ToolOutput:
        path = path_of(args)
        content = args.get("content")
        if not isinstance(content, str):
            raise ToolError("content must be text")
        overwrite = args.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise ToolError("overwrite must be true or false")
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            raise ToolError("content must be valid text") from None
        with self._folders.resolve(path, write=True) as target:
            if overwrite:
                _replace(target, data)
            else:
                _write_new(target.parent_fd, target.name, data, 0o600)
        text = f"wrote {len(data)} bytes to {target.path}"
        return ToolOutput(text, text)


class DeleteFileTool:
    """Moves a file to the Trash, through quarantine. Always needs approval."""

    name = "delete_file"
    description = "Move a file to the Trash. The user is always asked first."
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders, trash: Trash) -> None:
        self._folders = folders
        self._trash = trash
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "The file to delete. A relative path starts in the first "
                    "allowed folder.",
                }
            },
            "required": ["path"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Always risky, whatever the arguments."""
        return Risky(f"delete {args.get('path')}")

    def describe(self, args: JsonObject) -> str:
        return f"move {_where(self._folders, args)} to the Trash"

    async def run(self, args: JsonObject) -> ToolOutput:
        with self._folders.resolve(path_of(args), write=True) as target:
            try:
                info = os.lstat(target.name, dir_fd=target.parent_fd)
            except OSError as error:
                raise ToolError(why_refused(error)) from None
            if stat.S_ISDIR(info.st_mode):
                raise ToolError("only files can be deleted, not folders")
            held = quarantine(target)
        try:
            self._trash(held)
        except Exception:  # noqa: BLE001 - whatever the Trash raises, the file stays quarantined
            raise ToolError(f"could not move it to the Trash; it is kept at {held}") from None
        with contextlib.suppress(OSError):
            os.rmdir(os.path.dirname(held))
        return ToolOutput(
            f"moved {target.path} to the Trash", f"moved {target.path} to the Trash (via {held})"
        )


def _shown(sign: str, text: str) -> list[str]:
    """The lines of `text` for an approval, each marked with `sign`, cut by count and by width."""
    lines = text.split("\n")
    shown = [
        f"{sign} {escaped(line[:EDIT_PREVIEW_WIDTH])}"
        + ("..." if len(line) > EDIT_PREVIEW_WIDTH else "")
        for line in lines[:EDIT_PREVIEW_LINES]
    ]
    if len(lines) > EDIT_PREVIEW_LINES:
        shown.append(f"{sign} ... {len(lines) - EDIT_PREVIEW_LINES} more lines")
    return shown


def _line_count(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def _touched(parts: list[str], new: str) -> str:
    """The line numbers, in the new file, that the replacements cover."""
    extra = new.count("\n")
    last_offset = max(extra - int(new.endswith("\n")), 0)
    line = 1 + parts[0].count("\n")
    ranges: list[str] = []
    for part in parts[1:]:
        ranges.append(str(line) if last_offset == 0 else f"{line}-{line + last_offset}")
        line += extra + part.count("\n")
    listed = ", ".join(ranges[:MAX_RANGES])
    if len(ranges) > MAX_RANGES:
        listed += f" and {len(ranges) - MAX_RANGES} more"
    return f"{'line' if len(ranges) == 1 and last_offset == 0 else 'lines'} {listed}"


class EditFileTool:
    """Replaces exact text in an existing file. Always needs approval."""

    name = "edit_file"
    description = (
        "Change part of an existing text file: replace the exact text `old` with `new`. "
        "`old` must occur exactly once unless replace_all is set; otherwise nothing changes. "
        "The user is always asked first."
    )
    source: ToolSource = BuiltIn()

    def __init__(self, folders: AllowedFolders, max_read_bytes: int) -> None:
        self._folders = folders
        self._max = max_read_bytes
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "The file to edit. A relative path starts in the first "
                    "allowed folder.",
                },
                "old": {"type": "string", "description": "The exact text to replace."},
                "new": {"type": "string", "description": "The text to put in its place."},
                "replace_all": {
                    "type": "boolean",
                    "description": "Replace every match, not just a single one.",
                },
            },
            "required": ["path", "old", "new"],
        }

    def assess(self, args: JsonObject) -> Risk:
        """Always risky, whatever the arguments."""
        return Risky(f"edit {args.get('path')}")

    def describe(self, args: JsonObject) -> str:
        old, new = args.get("old"), args.get("new")
        lines = [
            f"edit {_where(self._folders, args)}",
            *_shown("-", old if isinstance(old, str) else ""),
            *_shown("+", new if isinstance(new, str) else ""),
        ]
        return "\n".join(lines)

    async def run(self, args: JsonObject) -> ToolOutput:
        path = path_of(args)
        old, new, replace_all = args.get("old"), args.get("new"), args.get("replace_all", False)
        if not isinstance(old, str) or not old:
            raise ToolError("old must be the text to replace, and not empty")
        if not isinstance(new, str):
            raise ToolError("new must be text")
        if not isinstance(replace_all, bool):
            raise ToolError("replace_all must be true or false")
        try:
            new.encode("utf-8")
        except UnicodeEncodeError:
            raise ToolError("new must be valid text") from None
        with self._folders.resolve(path, write=True) as target:
            data = read_bytes(target, self._max)
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise ToolError("the file is not UTF-8 text") from None
            found = text.count(old)
            if found == 0:
                raise ToolError(f"old was found 0 matches in {target.path}; nothing was changed")
            if found > 1 and not replace_all:
                raise ToolError(
                    f"old was found {found} matches in {target.path}; add surrounding text "
                    "to make it unique, or set replace_all. Nothing was changed"
                )
            parts = text.split(old)
            result = new.join(parts).encode("utf-8")
            _replace(target, result)
        count = _line_count(result.decode("utf-8"))
        return ToolOutput(
            f"edited {target.path}: now {count} lines; changed {_touched(parts, new)}",
            f"edited {target.path}: {len(data)} -> {len(result)} bytes, "
            f"sha256 {hashlib.sha256(data).hexdigest()} -> {hashlib.sha256(result).hexdigest()}, "
            f"{found} replacements",
        )
