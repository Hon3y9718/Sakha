"""Allowed folders: the only way a file tool turns a path from the model into a file."""

from __future__ import annotations

import errno
import os
import stat
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from types import TracebackType

from agentos.core.tools import ToolError

MAX_PATH_CHARS = 4096
# Names srt protects by default (read from srt 0.0.84); a file planted here runs later, unsandboxed.
SRT_PROTECTED = (
    ".gitconfig",
    ".gitmodules",
    ".bashrc",
    ".bash_profile",
    ".zshrc",
    ".zprofile",
    ".profile",
    ".ripgreprc",
    ".mcp.json",
    ".vscode",
    ".idea",
    ".claude/commands",
    ".claude/agents",
)
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class Target:
    """A place inside an allowed folder: an open handle to its parent folder and the last name.

    The caller closes it (or uses `with`). Opening goes through the handle, so nothing is
    checked on a path and then opened by name.
    """

    def __init__(
        self,
        parent_fd: int,
        name: str,
        path: str,
        protected: Callable[[tuple[str, ...]], bool],
        root_fd: int,
        root_path: str,
    ) -> None:
        self.parent_fd = parent_fd
        self.name = name
        self.path = path  # the absolute path, for messages and the audit log
        self._protected = protected
        self.root_fd = root_fd  # the allowed folder this is in; owned by `AllowedFolders`
        self.root_path = root_path

    def hides(self, child: str) -> bool:
        """Whether an entry of this folder is protected, so a listing should leave it out."""
        return self._protected((child,))

    def hides_below(self, parts: tuple[str, ...]) -> bool:
        """Whether the path of these names below this folder is protected."""
        return self._protected(parts)

    def open(self, flags: int, mode: int = 0o600) -> int:
        """Opens the last name without following a symlink; raises `ToolError` if refused."""
        try:
            return os.open(
                self.name, flags | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=self.parent_fd
            )
        except OSError as error:
            raise ToolError(why_refused(error)) from None

    def close(self) -> None:
        """Closes the parent folder handle. Safe to call twice."""
        if self.parent_fd >= 0:
            os.close(self.parent_fd)
            self.parent_fd = -1

    def __enter__(self) -> Target:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()


class _Root:
    def __init__(self, fd: int, configured: tuple[str, ...], real: tuple[str, ...]) -> None:
        self.fd = fd
        self.configured = configured
        self.real = real


class AllowedFolders:
    """The folders the file tools may use, each held open from the start."""

    def __init__(self, folders: Sequence[Path], home: Path, agentos_home: Path) -> None:
        self._home = _parts(str(home))
        self._agentos = _fold(_parts(os.path.realpath(agentos_home)))
        self._roots: list[_Root] = []
        try:
            for folder in folders:
                self._roots.append(self._open_root(folder))
        except ToolError:
            self.close()
            raise

    def _open_root(self, folder: Path) -> _Root:
        if not folder.is_absolute():
            raise ToolError(f"allowed folder {str(folder)!r} must be an absolute path")
        real = _parts(os.path.realpath(folder))
        if _denied(real) or self._in_agentos(real):
            raise ToolError(f"allowed folder {str(folder)!r} is a protected place")
        try:
            fd = os.open("/" + "/".join(real), DIR_FLAGS)
        except OSError:
            raise ToolError(f"allowed folder {str(folder)!r} is not a folder") from None
        return _Root(fd, _parts(str(folder)), real)

    def _in_agentos(self, parts: tuple[str, ...]) -> bool:
        folded = _fold(parts)
        return folded[: len(self._agentos)] == self._agentos

    def resolve(self, raw: str, *, write: bool = False) -> Target:
        """The `Target` for a path from the model; raises `ToolError` if it is not allowed.

        With `write`, a path in or under `.git` or one of `SRT_PROTECTED` is also refused.
        """
        _check_text(raw)
        names = _parts(raw)
        if ".." in names:
            raise ToolError("a path may not contain '..'")
        if raw.startswith("/"):
            root, rest = self._locate(names)
        elif raw == "~" or raw.startswith("~/"):
            root, rest = self._locate(self._home + names[1:])
        elif self._roots:
            root, rest = self._roots[0], names
        else:
            raise ToolError("no folders are allowed")
        if self._protected(root, rest):
            raise ToolError("that path is protected")
        if write and _write_denied(rest):
            raise ToolError("that path is protected; files there run later outside the sandbox")
        fd, name = _walk(os.dup(root.fd), rest)
        return Target(
            fd,
            name,
            "/" + "/".join(root.real + rest),
            lambda below: self._protected(root, (*rest, *below)),
            root.fd,
            "/" + "/".join(root.real),
        )

    def _protected(self, root: _Root, rest: tuple[str, ...]) -> bool:
        return _denied(rest) or self._in_agentos(root.real + rest)

    def _locate(self, names: tuple[str, ...]) -> tuple[_Root, tuple[str, ...]]:
        for root in self._roots:
            for prefix in (root.configured, root.real):
                if names[: len(prefix)] == prefix:
                    return root, names[len(prefix) :]
        raise ToolError("that path is outside the allowed folders")

    @property
    def paths(self) -> tuple[str, ...]:
        """The real absolute path of each allowed folder."""
        return tuple("/" + "/".join(root.real) for root in self._roots)

    def close(self) -> None:
        """Closes every allowed folder handle."""
        for root in self._roots:
            os.close(root.fd)
        self._roots.clear()


def _check_text(raw: str) -> None:
    if not raw or len(raw) > MAX_PATH_CHARS:
        raise ToolError(f"a path must be 1 to {MAX_PATH_CHARS} characters")
    if any(unicodedata.category(char) == "Cc" for char in raw):
        raise ToolError("a path may not contain control characters")
    try:
        raw.encode()
    except UnicodeEncodeError:
        raise ToolError("a path must be valid text") from None


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part not in ("", "."))


def _fold(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Names as a case-insensitive volume reads them (macOS ignores case by default)."""
    return tuple(unicodedata.normalize("NFC", part).casefold() for part in parts)


def _denied(parts: tuple[str, ...]) -> bool:
    """Whether a name in the path is one the file tools never touch."""
    names = _fold(parts)
    return any(
        name == ".ssh"
        or name == ".agentos-quarantine"
        or name.startswith(".env")
        or name.endswith((".keychain", ".keychain-db"))
        or (name == ".git" and names[i + 1 : i + 2] == ("config",))
        for i, name in enumerate(names)
    )


def _write_denied(parts: tuple[str, ...]) -> bool:
    """Whether the path is in or under `.git` or a name srt protects (a write could plant code)."""
    path = "/" + "/".join(_fold(parts)) + "/"
    return any(f"/{name}/" in path for name in (".git", *SRT_PROTECTED))


def _walk(fd: int, names: tuple[str, ...]) -> tuple[int, str]:
    """Opens each folder in turn from `fd` without following symlinks; returns the parent handle.

    Closes the handle it holds if anything fails.
    """
    try:
        for name in names[:-1]:
            child = os.open(name, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        last = names[-1] if names else "."
        try:
            if stat.S_ISLNK(os.lstat(last, dir_fd=fd).st_mode):
                raise ToolError("symlinks are not followed")
        except FileNotFoundError:
            pass  # a file that does not exist yet is fine
        return fd, last
    except OSError as error:
        os.close(fd)
        raise ToolError(why_refused(error)) from None
    except ToolError:
        os.close(fd)
        raise


def why_refused(error: OSError) -> str:
    """A reason for the model, without the operating system's wording or paths."""
    if error.errno == errno.ENOENT:
        return "no such file or folder"
    if error.errno == errno.EEXIST:
        return "it already exists; replacing a file needs overwrite, which asks the user"
    if error.errno in (errno.ELOOP, errno.ENOTDIR):
        return "the path goes through a symlink or something that is not a folder"
    return "that path cannot be opened"
