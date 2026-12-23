"""Fetching a skill from GitHub, GitLab or the web, and checking it (docs/PLAN.md, CHAT 13-17).

Only https on port 443 with certificate checks, no cookies, no credentials, no proxy or netrc
settings from the environment. Every host is named by the caller first (`hosts_to_contact`); a
redirect to a host the caller did not approve raises `HostNotApproved` so it can ask again.
"""

from __future__ import annotations

import asyncio
import gzip
import http.cookiejar
import io
import json
import logging
import re
import tarfile
import tempfile
import uuid
import zlib
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, urljoin, urlsplit

import httpx

from agentos.core.audit import Actor, AuditEvent, AuditLog, Outcome
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.logctx import log_event
from agentos.core.time import Clock
from agentos.skills.checks import CheckedSkill, CheckError, Entry, Kind, check, check_entries
from agentos.skills.sources import GitSource, Source, WebSource

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

MAX_DOWNLOAD = 5 * 1024 * 1024
MAX_UNPACKED = 64 * 1024 * 1024  # most a .tar.gz may expand to while it is read
MAX_REDIRECTS = 3
TIMEOUT = 30.0

_events = logging.getLogger("agentos.events")
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_REDIRECTS = {301, 302, 303, 307, 308}


class FetchError(Exception):
    """A skill could not be fetched or did not pass the check. The message says why."""


class HostNotApproved(Exception):
    """The download needs a host the user has not approved yet (a redirect). Ask, then retry."""

    def __init__(self, host: str) -> None:
        super().__init__(f"the download wants to contact {host}, which is not approved")
        self.host = host


@dataclass(frozen=True)
class FetchedSkill:
    """A downloaded skill that passed the check. `commit` is None for web sources."""

    checked: CheckedSkill
    commit: str | None
    size: int  # bytes downloaded


async def fetch_skill(
    source: Source,
    *,
    approved_hosts: Collection[str],
    transport: httpx.AsyncBaseTransport | None,
    audit: AuditLog,
    clock: Clock,
    user: UserId,
    timeout: float = TIMEOUT,
) -> FetchedSkill:
    """Downloads and checks `source`, and records `skill_fetched` whatever the outcome.

    Raises `HostNotApproved`, or `FetchError` for anything else; `AuditError` if the record
    cannot be written (the download is then discarded).
    """
    download = _Download({host.lower() for host in approved_hosts}, transport, timeout)
    commit: str | None = None
    outcome: Outcome = "error"
    try:
        async with download:
            if isinstance(source, GitSource):
                commit = await _commit_of(source, download)
            archive = await download.get(_download_url(source, commit))
        checked = _unpack(source, archive)
        outcome = "ok"
    except HostNotApproved:
        outcome = "denied"
        raise
    finally:
        record_fetch(audit, clock, user, source.host, commit, download.size, outcome)
    return FetchedSkill(checked, commit, download.size)


def record_fetch(
    audit: AuditLog,
    clock: Clock,
    user: UserId,
    host: str,
    commit: str | None,
    size: int,
    outcome: Outcome,
) -> None:
    """Writes the `skill_fetched` audit event and log record (never the content)."""
    detail: JsonObject = {"host": host, "commit": commit, "size": size}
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


class _Download:
    """One client for one fetch: no cookies, no environment settings, every host checked."""

    def __init__(
        self, approved: set[str], transport: httpx.AsyncBaseTransport | None, timeout: float
    ) -> None:
        self.size = 0
        self._approved = approved
        self._timeout = timeout
        self._client = httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": "agentos-skills", "Accept-Encoding": "identity"},
        )
        self._client.cookies.jar.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))

    async def __aenter__(self) -> _Download:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._client.aclose()

    async def get(self, url: str) -> bytes:
        """The body at `url`, following at most `MAX_REDIRECTS` redirects to approved hosts."""
        for _ in range(MAX_REDIRECTS + 1):
            host = self._check(url)
            try:
                async with asyncio.timeout(self._timeout):
                    body, location = await self._once(url, host)
            except TimeoutError:
                raise FetchError(f"{host} took more than {self._timeout:g} seconds") from None
            except httpx.HTTPError as error:
                raise FetchError(f"cannot reach {host} ({type(error).__name__})") from None
            if location is None:
                return body
            url = urljoin(url, location)
        raise FetchError(f"more than {MAX_REDIRECTS} redirects")

    def _check(self, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme != "https" or "@" in parts.netloc or parts.port not in (None, 443):
            raise FetchError("a redirect left plain https on port 443 or carried a login")
        host = (parts.hostname or "").lower()
        if host not in self._approved:
            raise HostNotApproved(host)
        return host

    async def _once(self, url: str, host: str) -> tuple[bytes, str | None]:
        async with self._client.stream("GET", url) as response:
            location = response.headers.get("location")
            if response.status_code in _REDIRECTS and location:
                return b"", location
            if response.status_code != 200:
                raise FetchError(f"{host} answered {response.status_code}")
            if response.headers.get("content-encoding", "identity") != "identity":
                raise FetchError(f"{host} sent a compressed answer, which is not accepted")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                self.size += len(chunk)
                if len(body) > MAX_DOWNLOAD:
                    raise FetchError("a download is over 5 MiB, so it was cut off")
            return bytes(body), None


async def _commit_of(source: GitSource, download: _Download) -> str:
    """The full commit id of the source's branch, tag or default branch."""
    ref = source.ref
    if source.host == "github.com":
        url = f"https://api.github.com/repos/{source.owner}/{source.repo}/commits/"
        key = "sha"
        ref = quote(ref or "HEAD", safe="")
    else:
        project = quote(f"{source.owner}/{source.repo}", safe="")
        url = f"https://gitlab.com/api/v4/projects/{project}"
        if ref is None:
            ref = _json_text(await download.get(url), "default_branch")
        url += "/repository/commits/"
        key = "id"
        ref = quote(ref, safe="")
    commit = _json_text(await download.get(url + ref), key)
    if not _COMMIT.fullmatch(commit):
        raise FetchError("the host did not answer with a full commit id")
    return commit


def _json_text(body: bytes, key: str) -> str:
    try:
        value = json.loads(body).get(key)
    except ValueError, AttributeError:
        value = None
    if not isinstance(value, str):
        raise FetchError(f"the host's answer has no usable {key!r}")
    return value


def _download_url(source: Source, commit: str | None) -> str:
    if isinstance(source, WebSource):
        return source.url
    if source.host == "github.com":
        return f"https://codeload.github.com/{source.owner}/{source.repo}/tar.gz/{commit}"
    project = quote(f"{source.owner}/{source.repo}", safe="")
    return f"https://gitlab.com/api/v4/projects/{project}/repository/archive.tar.gz?sha={commit}"


def _unpack(source: Source, data: bytes) -> CheckedSkill:
    """Runs the install check over the archive as it is read; any problem is a `FetchError`."""
    try:
        if isinstance(source, GitSource):
            name = (source.folder or source.repo).rsplit("/", 1)[-1]
            return check_entries(_tar_entries(data, True, source.folder), name)
        path = urlsplit(source.url).path.split("/")
        match source.kind:
            case "tar.gz":
                name = path[-1].removesuffix(".tar.gz")
                return check_entries(_tar_entries(data, False, None), name)
            case "zip":
                return _check_zip(data, path[-1].removesuffix(".zip"))
            case "skill_md":
                if not path[-2]:
                    raise FetchError("cannot tell the skill's name from the address")
                entry = Entry("SKILL.md", Kind.FILE, False, lambda limit: data[:limit])
                return check_entries([entry], path[-2])
    except CheckError as error:
        raise FetchError(str(error)) from None
    except tarfile.TarError, EOFError, OSError, zlib.error:
        raise FetchError("the download is not a readable archive") from None


def _check_zip(data: bytes, name: str) -> CheckedSkill:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, f"{name}.zip")
        path.write_bytes(data)
        return check(path)


class _Capped(io.RawIOBase):
    """A reader that fails once more than `MAX_UNPACKED` bytes have come out of it."""

    def __init__(self, stream: gzip.GzipFile) -> None:
        self._stream = stream
        self._left = MAX_UNPACKED

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer) -> int:
        view = memoryview(buffer).cast("B")
        data = self._stream.read(len(view))
        self._left -= len(data)
        if self._left < 0:
            raise FetchError("the archive expands to far too much data")
        view[: len(data)] = data
        return len(data)


def _tar_entries(data: bytes, strip_top: bool, folder: str | None) -> Iterator[Entry]:
    """The files of a `.tar.gz`, optionally without its top folder and only those in `folder`."""
    stream = io.BufferedReader(_Capped(gzip.GzipFile(fileobj=io.BytesIO(data))))
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for member in archive:
            name = member.name.partition("/")[2] if strip_top else member.name
            if folder is not None:
                if not name.startswith(f"{folder}/"):
                    continue
                name = name.removeprefix(f"{folder}/")
            if not name:
                continue  # the top folder itself
            if member.isdir():
                yield Entry(name, Kind.DIR)
            elif member.isreg():
                yield Entry(name, Kind.FILE, bool(member.mode & 0o111), _reader(archive, member))
            else:
                yield Entry(name, Kind.OTHER)


def _reader(archive: tarfile.TarFile, member: tarfile.TarInfo) -> Callable[[int], bytes]:
    def read(limit: int) -> bytes:
        stream = archive.extractfile(member)
        assert stream is not None  # only regular files get a reader
        return stream.read(limit)

    return read
