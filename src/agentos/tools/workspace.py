"""The separate copy of the user's project a coding agent works in.

Every git command here runs with the user's and the repository's programs switched off: no hook,
fsmonitor, external diff, textconv, filter, credential helper, alias or pager can start. The
functions are async so the delegation tool can await them and cancel them.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import signal
import stat
import tempfile
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agentos.core.grants import fold

COPY_PREFIX = "agentos-copy-"
START_REF = "refs/agentos/start"
GIT_TIMEOUT_SECS = 120.0
_IDENTITY = ("-c", "user.name=AgentOS", "-c", "user.email=agentos@localhost")
# Overrides that win over every repository and user config file.
_HARDENED = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "core.attributesFile=/dev/null",
    "-c", "core.sshCommand=false",
    "-c", "core.askPass=",
    "-c", "diff.external=",
    "-c", "credential.helper=",
    "-c", "init.templateDir=",
    "-c", "gc.auto=0",
    "-c", "maintenance.auto=false",
    "-c", "commit.gpgsign=false",
    "-c", "tag.gpgsign=false",
    "-c", "protocol.ext.allow=never",
    "-c", "transfer.fsckObjects=true",
    "-c", "fetch.recurseSubmodules=false",
)  # fmt: skip


class WorkspaceError(Exception):
    """A step failed or was refused. The message is plain text and safe to show."""


@dataclass(frozen=True)
class FileChange:
    """One changed file as git counts it; a binary file has no line counts."""

    path: str
    added: int
    removed: int
    binary: bool


@dataclass(frozen=True)
class DiffStat:
    """What changed, counted by AgentOS from git, never taken from the agent."""

    files: tuple[FileChange, ...]

    @property
    def added(self) -> int:
        return sum(change.added for change in self.files)

    @property
    def removed(self) -> int:
        return sum(change.removed for change in self.files)


def _parts(path: str) -> tuple[str, ...]:
    return tuple(fold(tuple(part for part in path.split("/") if part)))


def check_project(folder: Path, *, allowed: Sequence[Path], home: Path, agentos_home: Path) -> Path:
    """The real path of a project folder that may be delegated, or `WorkspaceError`."""
    text = str(folder)
    if not folder.is_absolute() or any(unicodedata.category(c) == "Cc" for c in text):
        raise WorkspaceError(
            "the project folder must be an absolute path without control characters"
        )
    real = _parts(os.path.realpath(folder))
    real_home, real_agentos = _parts(os.path.realpath(home)), _parts(os.path.realpath(agentos_home))
    if (
        real == real_home
        or real_home[: len(real)] == real
        or real[: len(real_agentos)] == real_agentos
        or real_agentos[: len(real)] == real
    ):
        raise WorkspaceError(
            "the project folder cannot be the home folder, AgentOS's own folder, "
            "or a folder that contains one of them"
        )
    if not any(real[: len(root)] == root for root in map(_parts, map(os.path.realpath, allowed))):
        raise WorkspaceError("the project folder is not inside an allowed folder")
    real_path = Path(os.path.realpath(folder))
    try:
        is_folder = stat.S_ISDIR(os.lstat(real_path / ".git").st_mode)
    except OSError:
        is_folder = False
    if not is_folder:
        raise WorkspaceError(
            "the project folder must be the top of a git repository with a .git folder"
        )
    return real_path


def _check_branch(branch: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", branch) or ".." in branch:
        raise WorkspaceError("the branch name is not a plain git branch name")


async def _git(folder: Path, *args: str, identity: bool = False) -> str:
    """Runs one git command in `folder` with the hardened settings; returns its output as text."""
    if not folder.is_absolute() or not folder.is_dir():
        raise WorkspaceError("git needs an absolute folder that exists")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "cat",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_CEILING_DIRECTORIES": str(folder.parent),
    }
    command = ("git", "-C", str(folder), *_HARDENED, *(_IDENTITY if identity else ()), *args)
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=folder,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(GIT_TIMEOUT_SECS):
            out, _ = await process.communicate()
    except BaseException as error:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
        if isinstance(error, TimeoutError):
            raise WorkspaceError(f"git {args[0]} took too long") from None
        raise
    if process.returncode != 0:
        raise WorkspaceError(f"git {args[0]} failed")
    return out.decode(errors="replace")


async def make_copy(project: Path, *, parent: Path, branch: str) -> Path:
    """A separate copy of the project's HEAD on a new branch, with no remote; returns its folder."""
    _check_branch(branch)
    copy = Path(tempfile.mkdtemp(prefix=COPY_PREFIX, dir=parent))  # created 0700
    try:
        await _git(copy, "check-ref-format", f"refs/heads/{branch}")
        await _git(copy, "init", "-q")
        await _git(copy, "fetch", "-q", "--no-tags", "--", str(project), "HEAD")
        await _git(copy, "checkout", "--no-guess", "-b", branch, "FETCH_HEAD")
        await _git(copy, "update-ref", START_REF, "HEAD")
    except BaseException:
        shutil.rmtree(copy, ignore_errors=True)
        raise
    return copy


async def finish(copy: Path, *, branch: str) -> DiffStat:
    """Commits what the agent left onto `branch`, then counts the change from git."""
    _check_branch(branch)
    if (await _git(copy, "symbolic-ref", "-q", "HEAD")).strip() != f"refs/heads/{branch}":
        raise WorkspaceError("the copy is not on the expected branch")
    await _git(copy, "add", "-A")
    await _git(
        copy, "commit", "--allow-empty", "--no-verify", "--no-gpg-sign", "-m",
        "Changes made by the coding agent", identity=True,
    )  # fmt: skip
    numstat = await _git(
        copy, "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
        START_REF, f"refs/heads/{branch}", "--",
    )  # fmt: skip
    return DiffStat(tuple(_read_numstat(numstat)))


def _read_numstat(text: str) -> list[FileChange]:
    changes: list[FileChange] = []
    for entry in filter(None, text.split("\0")):
        added, removed, path = entry.split("\t", 2)
        binary = added == "-"
        changes.append(
            FileChange(path, 0 if binary else int(added), 0 if binary else int(removed), binary)
        )
    return changes


async def bring_back(project: Path, copy: Path, *, branch: str) -> None:
    """Fetches only `branch` from the copy as a new local branch; never checks it out."""
    _check_branch(branch)
    ref = f"refs/heads/{branch}"
    try:
        await _git(project, "show-ref", "--verify", "--quiet", ref)
    except WorkspaceError:
        pass
    else:
        raise WorkspaceError(f"the branch {branch} already exists in the project")
    await _git(
        project, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
        "--", str(copy), f"{ref}:{ref}",
    )  # fmt: skip


async def remove_copy(copy: Path) -> None:
    """Deletes a folder `make_copy` made; refuses anything else."""
    info = os.lstat(copy) if copy.name.startswith(COPY_PREFIX) and copy.exists() else None
    if info is None or not stat.S_ISDIR(info.st_mode) or not (copy / ".git").is_dir():
        raise WorkspaceError("that folder is not a copy made by AgentOS")
    await asyncio.to_thread(_rmtree, copy)


def _rmtree(copy: Path) -> None:
    # the agent may have removed its own folder permissions; give them back, then delete
    os.chmod(copy, 0o700)
    for folder, names, _files in os.walk(copy):
        names[:] = [name for name in names if not os.path.islink(os.path.join(folder, name))]
        for name in names:
            os.chmod(os.path.join(folder, name), 0o700)
    shutil.rmtree(copy)
