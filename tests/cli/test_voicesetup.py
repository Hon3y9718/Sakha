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


# Redirects: one hop, https only, to the exact host the model entry names

HOP = {"https://huggingface.co/m.bin": "us.aws.cdn.hf.co"}


def redirecting(
    seen: list[str], location: str | None, final: httpx.Response | None = None
) -> httpx.MockTransport:
    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "huggingface.co":
            headers = {"location": location} if location is not None else {}
            return httpx.Response(302, headers=headers)
        return final or httpx.Response(200, content=b"bytes")

    return httpx.MockTransport(reply)


def hop_downloader(transport: httpx.MockTransport) -> HttpxDownloader:
    return HttpxDownloader(transport=transport, redirects=HOP)


def test_voice_12_one_redirect_to_the_named_host_is_followed(tmp_path: Path) -> None:
    seen: list[str] = []
    transport = redirecting(seen, "https://us.aws.cdn.hf.co/repo/blob?sig=1")
    dest = tmp_path / "f"
    run(hop_downloader(transport).fetch("https://huggingface.co/m.bin", dest))
    assert dest.read_bytes() == b"bytes"
    assert seen == [
        "https://huggingface.co/m.bin",
        "https://us.aws.cdn.hf.co/repo/blob?sig=1",
    ]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/x",
        "http://us.aws.cdn.hf.co/x",
        "https://evilus.aws.cdn.hf.co/x",
        "https://us.aws.cdn.hf.co.evil.example/x",
        "https://us.aws.cdn.hf.co@evil.example/x",
        "https://user@us.aws.cdn.hf.co/x",
        "https://us.aws.cdn.hf.co:8443/x",
        "/relative/path",
        "",
    ],
)
def test_voice_12_a_redirect_anywhere_else_fails_and_is_not_requested(
    tmp_path: Path, location: str
) -> None:
    seen: list[str] = []
    transport = redirecting(seen, location)
    with pytest.raises(DownloadError):
        run(hop_downloader(transport).fetch("https://huggingface.co/m.bin", tmp_path / "f"))
    assert seen == ["https://huggingface.co/m.bin"]


def test_voice_12_a_redirect_without_a_location_fails(tmp_path: Path) -> None:
    with pytest.raises(DownloadError):
        run(
            hop_downloader(redirecting([], None)).fetch(
                "https://huggingface.co/m.bin", tmp_path / "f"
            )
        )


def test_voice_12_a_second_redirect_fails(tmp_path: Path) -> None:
    seen: list[str] = []
    transport = redirecting(
        seen,
        "https://us.aws.cdn.hf.co/x",
        httpx.Response(302, headers={"location": "https://us.aws.cdn.hf.co/y"}),
    )
    with pytest.raises(DownloadError):
        run(hop_downloader(transport).fetch("https://huggingface.co/m.bin", tmp_path / "f"))
    assert len(seen) == 2


def test_voice_12_the_redirected_file_must_answer_200(tmp_path: Path) -> None:
    transport = redirecting([], "https://us.aws.cdn.hf.co/x", httpx.Response(404))
    with pytest.raises(DownloadError):
        run(hop_downloader(transport).fetch("https://huggingface.co/m.bin", tmp_path / "f"))


def test_voice_12_a_model_that_names_no_redirect_host_never_follows_one(tmp_path: Path) -> None:
    seen: list[str] = []
    transport = redirecting(seen, "https://us.aws.cdn.hf.co/x")
    with pytest.raises(DownloadError):
        run(
            HttpxDownloader(transport=transport).fetch(
                "https://huggingface.co/m.bin", tmp_path / "f"
            )
        )
    assert seen == ["https://huggingface.co/m.bin"]


def test_voice_12_the_redirect_is_allowed_for_that_file_only(tmp_path: Path) -> None:
    transport = redirecting([], "https://us.aws.cdn.hf.co/x")
    with pytest.raises(DownloadError):
        run(hop_downloader(transport).fetch("https://huggingface.co/other.bin", tmp_path / "f"))
