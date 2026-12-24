"""`agentos voice setup`: the real downloader and the function the command calls."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path

import httpx

from agentos.cli.home import DATABASE_NAME
from agentos.cli.startup import Env, open_home
from agentos.core.ids import UserId
from agentos.core.secrets import Redactor
from agentos.core.time import SystemClock
from agentos.store.audit import SqliteAuditLog
from agentos.voice.models import MODELS
from agentos.voice.setup import Downloader, DownloadError, ModelEntry, ModelOutcome, run_setup

_REDIRECTS = (301, 302, 303, 307, 308)
_WORDS: dict[ModelOutcome, str] = {
    "downloaded": "downloaded",
    "declined": "not downloaded (you said no)",
    "hash_mismatch": "not saved: the file did not match its pinned hash",
    "failed": "the download failed",
    "unpack_failed": "downloaded, but it could not be unpacked safely",
}


class HttpxDownloader:
    """A `Downloader` over httpx.

    No redirect is followed, except that a url named in `redirects` may be sent once to its one
    allowed host over https. The caller still checks the hash of whatever arrives.
    """

    def __init__(
        self,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        redirects: Mapping[str, str] | None = None,
    ) -> None:
        self._timeout = timeout
        self._transport = transport
        self._redirects = redirects or {}

    async def fetch(self, url: str, dest: Path) -> None:
        if not url.startswith("https://"):
            raise DownloadError("only https addresses are downloaded")
        allowed = self._redirects.get(url)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                location = await _get(client, url, dest, follow=allowed is not None)
                if location is not None:
                    await _get(client, _redirect_target(location, allowed), dest, follow=False)
        except httpx.HTTPError as error:
            raise DownloadError(f"the download failed ({type(error).__name__})") from None
        except OSError as error:
            raise DownloadError(f"cannot write {dest}: {error.strerror}") from None


async def _get(client: httpx.AsyncClient, url: str, dest: Path, follow: bool) -> str | None:
    """Writes a 200 body to `dest`; returns the Location of a redirect if `follow`, else fails."""
    async with client.stream("GET", url) as reply:
        if follow and reply.status_code in _REDIRECTS:
            return reply.headers.get("location", "")
        if reply.status_code != 200:
            raise DownloadError(f"the server answered with status {reply.status_code}")
        with dest.open("wb") as stream:
            async for chunk in reply.aiter_bytes():
                stream.write(chunk)
    return None


def _redirect_target(location: str, allowed: str | None) -> str:
    try:
        target = httpx.URL(location)
    except httpx.InvalidURL:
        raise DownloadError("the redirect address is not valid") from None
    if (
        target.scheme != "https"
        or target.host != allowed
        or target.port is not None
        or target.userinfo
    ):
        raise DownloadError("the server redirected somewhere that is not allowed")
    return location


def run_voice_setup(
    env: Env, models: Sequence[ModelEntry] = MODELS, downloader: Downloader | None = None
) -> int:
    """`agentos voice setup`: asks once, downloads what is missing, prints a line per model."""
    home = open_home(env)

    async def ask(question: str) -> bool:
        if not env.interactive:
            return False
        return env.ask(f"{question} [y/N]: ").strip().lower() in ("y", "yes")

    if downloader is None:
        redirects = {m.url: m.redirect_host for m in models if m.redirect_host}
        downloader = HttpxDownloader(redirects=redirects)
    audit = SqliteAuditLog(home / DATABASE_NAME, Redactor([]))
    try:
        results = asyncio.run(
            run_setup(models, home, downloader, ask, audit, SystemClock(), UserId.local())
        )
    finally:
        audit.close()
    for result in results:
        env.out(f"{result.name}: {_WORDS[result.outcome]}")
    done = {r.name for r in results}
    for model in models:
        if model.name not in done:
            env.out(f"{model.name}: already present")
    return 0 if all(r.outcome == "downloaded" for r in results) else 1
