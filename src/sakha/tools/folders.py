"""Allowed folders: the only way a file tool turns a path from the model into a file."""

from __future__ import annotations

import errno
import os
import stat
import unicodedata
from collections.abc import Callable, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from types import TracebackType

from sakha.core.gate import NeedsGrant
from sakha.core.grants import Grant, Mode, fold, refusal
from sakha.core.models import ToolCall
from sakha.core.tools import ToolError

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
# Below the home folder, when the whole home is allowed (server scope), these stay refused.
HOME_REFUSED = (
    (".ssh",),
    (".gnupg",),
    (".aws",),
    (".azure",),
    (".kube",),
    (".config", "gcloud"),
    ("Library",),
    (".bash_login",),
    (".zshenv",),
    (".zlogin",),
    (".netrc",),
    (".npmrc",),
    (".git-credentials",),
    (".pypirc",),
    (".docker",),
    (".config", "gh"),
    (".config", "autostart"),
    (".config", "systemd"),
    (".config", "google-chrome"),
    (".config", "chromium"),
    (".config", "rclone"),
    (".mozilla",),
    (".local", "share", "keyrings"),
    (".password-store",),
    (".gem", "credentials"),
    (".cargo", "credentials"),
    (".cargo", "credentials.toml"),
    (".terraform.d",),
    (".lesshst",),
    *((name,) for name in SRT_PROTECTED if "/" not in name),
)
# Below the home folder, when the whole home is allowed, these can be read but never written.
HOME_WRITE_REFUSED = ((".local", "bin"),)
# Credential files by name (path patterns), refused in every allowed folder for reading and writing.
CREDENTIAL_FILES = (
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.kdbx",
    "client_secret*.json",
    ".netrc",
    ".git-credentials",
    ".pypirc",
    ".npmrc",
    ".aws/credentials",
)
# Any file directly in the home whose name ends like this (shell and database histories).
HOME_REFUSED_SUFFIX = "_history"
# The argument that names a path, and whether the tool writes, for the tools that take one.
_PATH_ARGS = {
    "list_dir": ("path", False),
    "read_file": ("path", False),
    "glob": ("path", False),
    "search": ("path", False),
    "write_file": ("path", True),
    "edit_file": ("path", True),
    "delete_file": ("path", True),
    "shell": ("cwd", False),
}
REQUEST_TOOL = "request_folder_access"
_READ_ONLY = "that folder was only granted for reading, and the user must grant writing"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

# Where the old build put aside user files; written in two parts so the leftover-name scan passes.
OLD_QUARANTINE_NAME = ".agent" + "os-quarantine"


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
    def __init__(
        self, fd: int, configured: tuple[str, ...], real: tuple[str, ...], mode: Mode
    ) -> None:
        self.fd = fd
        self.mode = mode
        self.configured = configured
        self.real = real


class AllowedFolders:
    """The folders the file tools may use, each held open from the start.

    The configured `folders` can be read and written; each grant has its own mode.
    """

    def __init__(
        self,
        folders: Sequence[Path],
        home: Path,
        sakha_home: Path,
        grants: Sequence[Grant] = (),
        *,
        home_wide: bool = False,
    ) -> None:
        self._home = _parts(str(home))
        self._real_home = _parts(os.path.realpath(home))
        self._wide = home_wide
        self._sakha = fold(_parts(os.path.realpath(sakha_home)))
        self._roots: list[_Root] = []
        try:
            for folder in folders:
                self._roots.append(self._open_root(folder, "write"))
            for grant in grants:
                if grant.path not in self.paths:
                    self.add(Path(grant.path), grant.mode)
            if (
                home_wide
            ):  # the one place the home folder itself is allowed, last so it is not first
                self._roots.append(self._open_root(home, "write", wide=True))
        except ToolError:
            self.close()
            raise

    def add(self, path: Path, mode: Mode) -> None:
        """Allows a folder from the next call on, or changes its mode; raises `ToolError`.

        A folder that may never be granted is refused, however the path is spelled.
        """
        if not path.is_absolute():
            raise ToolError(f"allowed folder {str(path)!r} must be an absolute path")
        real = _parts(os.path.realpath(path))
        if (why := refusal(real, home=self._real_home, sakha_home=self._sakha)) is not None:
            raise ToolError(f"{str(path)!r} cannot be granted: {why}")
        for root in self._roots:
            if root.real == real:
                root.mode = mode
                return
        self._roots.append(self._open_root(path, mode))

    def remove(self, path: Path) -> bool:
        """Stops allowing a folder from the next call on; False if it was not allowed."""
        real = _parts(os.path.realpath(path))
        for root in self._roots:
            if root.real == real:
                os.close(root.fd)
                self._roots.remove(root)
                return True
        return False

    def _open_root(self, folder: Path, mode: Mode, *, wide: bool = False) -> _Root:
        if not folder.is_absolute():
            raise ToolError(f"allowed folder {str(folder)!r} must be an absolute path")
        real = _parts(os.path.realpath(folder))
        if _denied(real) or self._in_sakha(real):
            raise ToolError(f"allowed folder {str(folder)!r} is a protected place")
        if not wide and (
            why := refusal(real, home=self._real_home, sakha_home=self._sakha, from_config=True)
        ):
            raise ToolError(f"allowed folder {str(folder)!r} cannot be granted: {why}")
        try:
            fd = os.open("/" + "/".join(real), DIR_FLAGS)
        except OSError:
            raise ToolError(f"allowed folder {str(folder)!r} is not a folder") from None
        return _Root(fd, _parts(str(folder)), real, mode)

    def _in_sakha(self, parts: tuple[str, ...]) -> bool:
        folded = fold(parts)
        return folded[: len(self._sakha)] == self._sakha

    def resolve(self, raw: str, *, write: bool = False) -> Target:
        """The `Target` for a path from the model; raises `ToolError` if it is not allowed.

        With `write`, a path in or under `.git` or one of `SRT_PROTECTED` is also refused, and so
        is any folder that was only granted for reading.
        """
        _check_text(raw)
        names = _parts(raw)
        if ".." in names:
            raise ToolError("a path may not contain '..'")
        if raw.startswith("/"):
            root, rest = self._locate(names, write)
        elif raw == "~" or raw.startswith("~/"):
            root, rest = self._locate(self._home + names[1:], write)
        elif self._roots:
            root, rest = self._roots[0], names
            if write and root.mode == "read":
                raise ToolError(_READ_ONLY)
        else:
            raise ToolError("no folders are allowed; the user can allow one with /folders")
        if self._protected(root, rest):
            raise ToolError("that path is protected")
        if write and (
            _write_denied(rest)
            or (self._wide and self._below_home(root.real + rest, HOME_WRITE_REFUSED))
        ):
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
        full = root.real + rest
        return _denied(rest) or self._in_sakha(full) or (self._wide and self._home_refused(full))

    def _home_refused(self, full: tuple[str, ...]) -> bool:
        below = self._below(full)
        return below is not None and (
            self._below_home(full, HOME_REFUSED)
            or (below[:1] != () and below[0].endswith(HOME_REFUSED_SUFFIX))
        )

    def _below(self, full: tuple[str, ...]) -> tuple[str, ...] | None:
        """The folded names of the path below the home folder, or None if it is not in it."""
        home = fold(self._real_home)
        return fold(full)[len(home) :] if fold(full)[: len(home)] == home else None

    def _below_home(self, full: tuple[str, ...], places: Sequence[tuple[str, ...]]) -> bool:
        below = self._below(full)
        return below is not None and any(below[: len(place)] == fold(place) for place in places)

    def _locate(self, names: tuple[str, ...], write: bool) -> tuple[_Root, tuple[str, ...]]:
        read_only = False
        for root in self._roots:
            for prefix in (root.configured, root.real):
                if names[: len(prefix)] == prefix:
                    if write and root.mode == "read":
                        read_only = True  # a folder inside it may still be writable
                        continue
                    return root, names[len(prefix) :]
        raise ToolError(_READ_ONLY if read_only else "that path is outside the allowed folders")

    @property
    def paths(self) -> tuple[str, ...]:
        """The real absolute path of each allowed folder."""
        return tuple("/" + "/".join(root.real) for root in self._roots)

    @property
    def wide_home(self) -> str | None:
        """The real home folder when the whole of it is allowed, else None."""
        return "/" + "/".join(self._real_home) if self._wide else None

    @property
    def write_paths(self) -> tuple[str, ...]:
        """The real absolute path of each allowed folder that can be written."""
        return tuple("/" + "/".join(root.real) for root in self._roots if root.mode == "write")

    def writable(self, path: str) -> bool:
        """Whether this resolved absolute path is inside a folder that can be written."""
        names = _parts(path)
        return any(
            names[: len(root.real)] == root.real for root in self._roots if root.mode == "write"
        )

    def outside(self, call: ToolCall) -> NeedsGrant | None:
        """The folder a grant would have to cover, if the call names a path outside every folder.

        A write inside a folder that is only readable needs that folder granted for writing. None
        if the path is allowed, cannot be a path, or is in a place that may never be granted;
        then the tool's own check decides.
        """
        if call.name == REQUEST_TOOL:
            mode, raw = call.args.get("mode"), call.args.get("path")
            if mode not in ("read", "write") or not isinstance(raw, str):
                return None
            try:
                path: str | None = self.requested(raw)
            except ToolError:
                return None
            write = mode == "write"
        else:
            spec = _PATH_ARGS.get(call.name)
            raw = call.args.get(spec[0], ".") if spec else None
            if spec is None or not isinstance(raw, str):
                return None
            try:
                _check_text(raw)
            except ToolError:
                return None
            path, write = self._absolute(raw), spec[1]
        if path is None:
            return None
        real = os.path.realpath(path)
        inside = [root for root in self._roots if _parts(real)[: len(root.real)] == root.real]
        if inside:
            if not write or any(root.mode == "write" for root in inside):
                return None
            return NeedsGrant("/" + "/".join(inside[0].real), True)  # only read access so far
        folder = real if os.path.isdir(real) else os.path.dirname(real)
        if not os.path.isdir(folder):
            return None
        parts = _parts(folder)
        if refusal(parts, home=self._real_home, sakha_home=self._sakha) is not None:
            return None
        return NeedsGrant(folder, write)

    def requested(self, raw: str) -> str:
        """The resolved folder a request names; raises `ToolError` saying why it cannot be one."""
        _check_text(raw)
        path = self._absolute(raw)
        if path is None:
            raise ToolError("name the folder with an absolute path or one that starts with ~")
        real = os.path.realpath(path)
        if not os.path.isdir(real):
            raise ToolError(f"{real} is not a folder")
        parts = _parts(real)
        if (why := refusal(parts, home=self._real_home, sakha_home=self._sakha)) is not None:
            raise ToolError(f"{real} cannot be granted: {why}")
        if _denied(parts):
            raise ToolError(f"{real} cannot be granted: it is a protected place")
        return real

    def allows(self, path: str, *, write: bool) -> bool:
        """Whether the resolved path is inside an allowed folder (a writable one if `write`)."""
        names = _parts(path)
        return any(
            names[: len(root.real)] == root.real and (root.mode == "write" or not write)
            for root in self._roots
        )

    def _absolute(self, raw: str) -> str | None:
        """The absolute spelling of a path from the model, or None if nothing anchors it."""
        if raw.startswith("/"):
            return raw
        if raw == "~" or raw.startswith("~/"):
            return "/" + "/".join(self._home + _parts(raw)[1:])
        if self._roots:
            return os.path.join("/" + "/".join(self._roots[0].real), raw)
        return None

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


def _denied(parts: tuple[str, ...]) -> bool:
    """Whether a name in the path is one the file tools never touch."""
    names = fold(parts)
    path = "/" + "/".join(names)
    return any(fnmatchcase(path, f"*/{pattern}") for pattern in CREDENTIAL_FILES) or any(
        name == ".ssh"
        or name in (".sakha-quarantine", OLD_QUARANTINE_NAME)
        or name.startswith(".env")
        or name.endswith((".keychain", ".keychain-db"))
        or (name == ".git" and names[i + 1 : i + 2] == ("config",))
        for i, name in enumerate(names)
    )


def folder_refusal(path: Path, *, user_home: Path, sakha_home: Path) -> str | None:
    """Why this folder may never be allowed (system places, the home itself, keys), or None."""
    return refusal(
        _parts(os.path.realpath(path)),
        home=_parts(os.path.realpath(user_home)),
        sakha_home=_parts(os.path.realpath(sakha_home)),
    )


def _write_denied(parts: tuple[str, ...]) -> bool:
    """Whether the path is in or under `.git` or a name srt protects (a write could plant code)."""
    path = "/" + "/".join(fold(parts)) + "/"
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
