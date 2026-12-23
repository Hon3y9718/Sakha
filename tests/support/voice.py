"""Fakes and helpers for voice tests: no microphone, no engine, no network."""

import hashlib
import socket
import wave
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import NoReturn

import pytest

from agentos.voice.audio import FRAME_BYTES, VoiceError

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "voice"


def read_frames(path: Path) -> list[bytes]:
    """The 20 ms frames of a 16 kHz mono 16-bit WAV file (a short last frame is dropped)."""
    with wave.open(str(path), "rb") as wav:
        data = wav.readframes(wav.getnframes())
    return [data[i : i + FRAME_BYTES] for i in range(0, len(data) - FRAME_BYTES + 1, FRAME_BYTES)]


def audio_hash(frames: list[bytes]) -> str:
    return hashlib.sha256(b"".join(frames)).hexdigest()


class FakeAudioSource:
    """Replays a WAV fixture and records opening and closing; `fail` is raised on open."""

    def __init__(self, path: Path, fail: VoiceError | None = None) -> None:
        self._frames = read_frames(path)
        self._fail = fail
        self.events: list[str] = []

    async def open(self) -> None:
        if self._fail is not None:
            raise self._fail
        self.events.append("open")

    async def frames(self) -> AsyncIterator[bytes]:
        for frame in self._frames:
            yield frame

    async def close(self) -> None:
        self.events.append("close")


class FakeRecogniser:
    """Answers with the transcript for the audio's hash and keeps every frame it was given."""

    def __init__(self, transcripts: Mapping[str, str]) -> None:
        self._transcripts = transcripts
        self.frames: list[bytes] = []

    async def transcribe(self, frames: AsyncIterator[bytes]) -> str:
        async for frame in frames:
            self.frames.append(frame)
        return self._transcripts.get(audio_hash(self.frames), "")


class FakeWakeDetector:
    """Fires on the frame with the given zero-based index."""

    def __init__(self, fire_at: int) -> None:
        self._fire_at = fire_at
        self._seen = 0

    def feed(self, frame: bytes) -> bool:
        fired = self._seen == self._fire_at
        self._seen += 1
        return fired


def _blocked(*_args: object, **_kwargs: object) -> NoReturn:
    raise OSError("network blocked in voice tests")


def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes connecting and name lookups fail; local socket pairs still work."""
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)
