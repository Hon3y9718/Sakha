"""Fakes and helpers for voice tests: no microphone, no engine, no network."""

import asyncio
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


class LiveAudioSource(FakeAudioSource):
    """Like a microphone that never runs out: the fixture repeats, with a pause between frames.

    `fail_after` raises a plain error after that many frames, as a device that goes away would.
    """

    def __init__(self, path: Path, fail_after: int | None = None) -> None:
        super().__init__(path)
        self._fail_after = fail_after
        self.emitted = 0

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            for frame in self._frames:
                if self.emitted == self._fail_after:
                    raise OSError("device unplugged")
                self.emitted += 1
                await asyncio.sleep(0)
                yield frame


class FixedRecogniser:
    """Always hears `text`, keeps every frame it was given, and raises `fail` if one is set."""

    def __init__(self, text: str = "", fail: Exception | None = None) -> None:
        self._text = text
        self._fail = fail
        self.frames: list[bytes] = []

    async def transcribe(self, frames: AsyncIterator[bytes]) -> str:
        async for frame in frames:
            self.frames.append(frame)
        if self._fail is not None:
            raise self._fail
        return self._text


class StuckRecogniser:
    """Takes its frames and then waits forever; `cancelled` says whether it was stopped."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = False

    async def transcribe(self, frames: AsyncIterator[bytes]) -> str:
        async for _ in frames:
            pass
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return ""


def level_frame(level: int) -> bytes:
    """One frame holding a constant sample: 0 is silence, 1000 or more counts as speech."""
    return level.to_bytes(2, "little", signed=True) * (FRAME_BYTES // 2)


class ScriptedAudioSource(FakeAudioSource):
    """Plays the given frames once and then ends, recording opening and closing."""

    def __init__(self, frames: list[bytes]) -> None:
        self._frames = frames
        self._fail = None
        self.events = []


class ScriptedWakeDetector:
    """Fires on every frame whose zero-based index is in `fire_at`."""

    def __init__(self, fire_at: set[int]) -> None:
        self._fire_at = fire_at
        self.frames: list[bytes] = []

    def feed(self, frame: bytes) -> bool:
        self.frames.append(frame)
        return len(self.frames) - 1 in self._fire_at
