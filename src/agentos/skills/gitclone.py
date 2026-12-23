"""Fetching a skill from any https git host with a sandboxed clone (docs/PLAN.md, CHAT 23).

The clone runs only inside the shell sandbox, with just the approved host reachable, no hooks,
filters, submodules, credentials, prompts or user git settings. The file list and sizes are read
before anything is checked out, so a small download cannot unpack into a huge tree.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from agentos.core.audit import Actor, AuditEvent, AuditLog, Outcome
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.logctx import log_event
from agentos.core.time import Clock
from agentos.skills.checks import MAX_BYTES, MAX_FILES, CheckError, check
from agentos.skills.fetch import MAX_DOWNLOAD, FetchedSkill, FetchError, HostNotApproved
from agentos.skills.sources import CloneSource
from agentos.tools.runner import RunnerClient, RunnerError, RunReport, RunRequest, clean

TIMEOUT = 60.0  # seconds each step may take

_events = logging.getLogger("agentos.events")
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_LANG = "en_US.UTF-8"
# Settings on every git command: https only (also for redirects), nothing that runs code.
_SAFE = (
    "-c",
    "protocol.allow=never",
    "-c",
    "protocol.https.allow=always",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "credential.helper=",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "submodule.recurse=false",
    "-c",
    "filter.lfs.process=",
    "-c",
    "filter.lfs.smudge=",
    "-c",
    "filter.lfs.clean=",
    "-c",
    "filter.lfs.required=false",
)
_BLOCKS = MAX_DOWNLOAD // 512  # `ulimit -f` counts 512-byte blocks


async def clone_skill(
    source: CloneSource,
    *,
    approved_host: str,
    runner: RunnerClient,
    path: str,
    home: str,
    agentos_home: str,
    audit: AuditLog,
    clock: Clock,
    user: UserId,
    timeout: float = TIMEOUT,
) -> FetchedSkill:
    """Clones and checks `source`, and records `skill_fetched` whatever the outcome.

    `path` is the PATH git is found on, `home` and `agentos_home` stay unreadable to it. Raises
    `HostNotApproved` if `approved_host` is not the source's host, or `FetchError` for anything
    else; `AuditError` if the record cannot be written (the clone is then discarded).
    """
    commit: str | None = None
    size = 0
    outcome: Outcome = "error"
    scratch = tempfile.mkdtemp(prefix="agentos-clone-")
    try:
        if approved_host.lower() != source.host:
            outcome = "denied"
            raise HostNotApproved(source.host)
        if shutil.which("git", path=path) is None:
            raise FetchError("git is not installed (it was not found on the shell path)")
        step = _Steps(runner, source, os.path.realpath(scratch), path, home, agentos_home, timeout)
        await step.clone()
        commit = (await step.git("rev-parse", "HEAD")).strip()
        if not _COMMIT.fullmatch(commit):
            raise FetchError("git did not answer with a full commit id")
        size = _tree_size(await step.git("ls-tree", "-r", "-l", "-z", "HEAD"))
        await step.git("restore", "--source=HEAD", "--staged", "--worktree", "--", ".")
        shutil.rmtree(step.repo / ".git")
        checked = check(step.repo)
        outcome = "ok"
    except CheckError as error:
        raise FetchError(str(error)) from None
    except OSError as error:
        raise FetchError(f"cannot read the clone ({type(error).__name__})") from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        detail: JsonObject = {"host": source.host, "commit": commit, "size": size}
        audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=clock.now(),
                user=user,
                task=None,
                actor=Actor("user", "cli"),
                kind="skill_fetched",
                outcome=outcome,
                detail=detail,
            )
        )
        level = logging.INFO if outcome == "ok" else logging.WARNING
        log_event(_events, "skill_fetched", level, **detail, outcome=outcome)
    return FetchedSkill(checked, commit, size)


class _Steps:
    """The git commands of one clone, each run in its own sandbox with the same scratch folder."""

    def __init__(
        self,
        runner: RunnerClient,
        source: CloneSource,
        scratch: str,
        path: str,
        home: str,
        agentos_home: str,
        timeout: float,
    ) -> None:
        self._runner = runner
        self._source = source
        self._scratch = scratch
        self._timeout = timeout
        self._path = path
        self._deny_read = [home, agentos_home]
        self.name = urlsplit(source.url).path.rsplit("/", 1)[-1].removesuffix(".git")
        self.repo = Path(scratch, self.name)
        os.mkdir(f"{scratch}/home", 0o700)
        os.mkdir(f"{scratch}/tmp", 0o700)

    async def clone(self) -> None:
        """The shallow clone, without checking anything out; the only step that has network."""
        ref = ["--branch", self._source.ref] if self._source.ref is not None else []
        git = shlex.join(
            [
                "git",
                *_SAFE,
                "clone",
                "--depth",
                "1",
                "--no-checkout",
                "--no-recurse-submodules",
                "--single-branch",
                "--no-tags",
                *ref,
                "--",
                self._source.url,
                self.name,
            ]
        )
        await self._run(f"ulimit -f {_BLOCKS}; {git}", self._scratch, [self._source.host])

    async def git(self, *args: str) -> str:
        """What a git command printed, run inside the clone with no network."""
        return await self._run(shlex.join(["git", *_SAFE, *args]), str(self.repo), [])

    async def _run(self, command: str, cwd: str, hosts: list[str]) -> str:
        request = RunRequest(
            id=uuid.uuid7().hex,
            command=command,
            cwd=cwd,
            env={
                "PATH": self._path,
                "HOME": f"{self._scratch}/home",
                "LANG": _LANG,
                "TMPDIR": f"{self._scratch}/tmp",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_ALLOW_PROTOCOL": "https",
                "GIT_LFS_SKIP_SMUDGE": "1",
            },
            config={
                "filesystem": {
                    "denyRead": [*self._deny_read],
                    "allowRead": [self._scratch],
                    "allowWrite": [self._scratch],
                    "denyWrite": [],
                },
                "network": {"allowedDomains": [*hosts]},
            },
        )
        try:
            report = await self._runner.run(request, timeout=self._timeout, on_domain=_refuse)
        except RunnerError as error:
            raise FetchError(f"the shell sandbox failed: {error}") from None
        return _stdout(report, self._timeout)


async def _refuse(_host: str, _port: int | None) -> bool:
    return False


def _stdout(report: RunReport, timeout: float) -> str:
    if report.timed_out:
        raise FetchError(f"git took more than {timeout:g} seconds")
    if report.dropped:
        raise FetchError("git printed too much, so the repository is too big to be a skill")
    if report.blocked:
        raise FetchError(f"git wanted to reach {', '.join(report.blocked)}, which is not approved")
    if report.code != 0:
        why = clean(report.stderr) or "no reason given"
        raise FetchError(
            f"git failed ({report.code if report.signal is None else report.signal}): {why}"
        )
    return report.stdout


def _tree_size(listing: str) -> int:
    """The total bytes of the files `git ls-tree -r -l -z` lists; refuses a repository too big."""
    if listing and not listing.endswith("\0"):
        raise FetchError("git's list of files was not understood")
    entries = listing.split("\0")[:-1]
    total = 0
    for entry in entries:
        header, _, name = entry.partition("\t")
        fields = header.split()
        if len(fields) != 4 or not name or not (fields[3].isdigit() or fields[3] == "-"):
            raise FetchError("git's list of files was not understood")
        total += int(fields[3]) if fields[3].isdigit() else 0
    if len(entries) > MAX_FILES or total > MAX_BYTES:
        raise FetchError("the repository is too big to be a skill")
    return total
