"""The real model downloader, tested over a fake transport and never the network."""

import asyncio
from collections.abc import Coroutine
from pathlib import Path

import httpx
import pytest

from agentos.cli.voicesetup import HttpxDownloader
from agentos.voice.setup import DownloadError


def run(coro: Coroutine[None, None, None]) -> None:
    asyncio.run(coro)


def downloader(handler: httpx.MockTransport) -> HttpxDownloader:
    return HttpxDownloader(transport=handler)


def test_voice_12_downloader_streams_the_body_into_the_file(tmp_path: Path) -> None:
    seen: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"abc" * 1000)

    dest = tmp_path / "x.part"
    run(downloader(httpx.MockTransport(reply)).fetch("https://h.example/a/b.bin", dest))
    assert dest.read_bytes() == b"abc" * 1000
    assert seen == ["https://h.example/a/b.bin"]


@pytest.mark.parametrize("status", [301, 302, 403, 404, 500])
def test_voice_12_downloader_fails_on_any_status_but_200_and_never_follows(
    tmp_path: Path, status: int
) -> None:
    def reply(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"location": "https://evil.example/x"})

    with pytest.raises(DownloadError):
        run(downloader(httpx.MockTransport(reply)).fetch("https://h.example/a", tmp_path / "f"))


def test_voice_12_downloader_reports_a_dropped_connection(tmp_path: Path) -> None:
    def reply(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(DownloadError):
        run(downloader(httpx.MockTransport(reply)).fetch("https://h.example/a", tmp_path / "f"))


def test_voice_12_downloader_refuses_a_plain_http_address(tmp_path: Path) -> None:
    def reply(_: httpx.Request) -> httpx.Response:
        raise AssertionError("must not be called")

    with pytest.raises(DownloadError):
        run(downloader(httpx.MockTransport(reply)).fetch("http://h.example/a", tmp_path / "f"))
