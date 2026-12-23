"""`agentos voice setup`: the real downloader and the function the command calls."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import httpx

from agentos.core.audit import AuditLog
from agentos.core.ids import UserId
from agentos.core.time import SystemClock
from agentos.voice.setup import Ask, DownloadError, ModelEntry, ModelResult, run_setup


class HttpxDownloader:
    """A `Downloader` over httpx. Redirects are not followed, so the host stays the pinned one."""

    def __init__(
        self, timeout: float = 60.0, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._timeout = timeout
        self._transport = transport

    async def fetch(self, url: str, dest: Path) -> None:
        if not url.startswith("https://"):
            raise DownloadError("only https addresses are downloaded")
        try:
            async with (
                httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client,
                client.stream("GET", url) as reply,
            ):
                if reply.status_code != 200:
                    raise DownloadError(f"the server answered with status {reply.status_code}")
                with dest.open("wb") as stream:
                    async for chunk in reply.aiter_bytes():
                        stream.write(chunk)
        except httpx.HTTPError as error:
            raise DownloadError(f"the download failed ({type(error).__name__})") from None
        except OSError as error:
            raise DownloadError(f"cannot write {dest}: {error.strerror}") from None


async def voice_setup(
    models: Sequence[ModelEntry], home: Path, ask: Ask, audit: AuditLog, user: UserId
) -> list[ModelResult]:
    """Runs voice setup with the real downloader and clock."""
    return await run_setup(models, home, HttpxDownloader(), ask, audit, SystemClock(), user)
