"""Recorded stand-ins for the speech libraries: no device, no model file, no network."""

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class Segment:
    text: str


class FakeStream:
    """A microphone stream: feeds the given blocks from the device thread's callback on start."""

    def __init__(
        self,
        on_frame: Callable[[bytes], None],
        blocks: list[bytes],
        fail_on_start: Exception | None = None,
    ) -> None:
        self._on_frame = on_frame
        self._blocks = blocks
        self._fail = fail_on_start
        self.events: list[str] = []

    def start(self) -> None:
        if self._fail is not None:
            raise self._fail
        self.events.append("start")
        for block in self._blocks:
            self._on_frame(block)

    def stop(self) -> None:
        self.events.append("stop")

    def close(self) -> None:
        self.events.append("close")


class StreamFactory:
    """Hands out one FakeStream, or raises `fail` as a refused or missing device would."""

    def __init__(
        self,
        blocks: list[bytes],
        fail: Exception | None = None,
        fail_on_start: Exception | None = None,
    ) -> None:
        self._blocks = blocks
        self._fail = fail
        self._fail_on_start = fail_on_start
        self.stream: FakeStream | None = None

    def __call__(self, on_frame: Callable[[bytes], None]) -> FakeStream:
        if self._fail is not None:
            raise self._fail
        self.stream = FakeStream(on_frame, self._blocks, self._fail_on_start)
        return self.stream


class FakeWhisperModel:
    """Answers every transcription with fixed segments and keeps what it was asked."""

    def __init__(self, texts: list[str]) -> None:
        self._texts = texts
        self.audio: list[NDArray[np.float32]] = []
        self.params: dict[str, object] = {}
        self.thread = 0

    def transcribe(self, media: NDArray[np.float32], **params: object) -> list[Segment]:
        self.audio.append(media)
        self.params = params
        self.thread = threading.get_ident()
        return [Segment(t) for t in self._texts]


class WhisperLoader:
    """Stands in for loading a model file; records the path and fails like the library on `fail`."""

    def __init__(self, model: FakeWhisperModel, fail: Exception | None = None) -> None:
        self._model = model
        self._fail = fail
        self.loaded: list[Path] = []

    def __call__(self, path: Path) -> FakeWhisperModel:
        self.loaded.append(path)
        if self._fail is not None:
            raise self._fail
        return self._model


class FakeKaldiRecogniser:
    """Reports the scripted result or partial for each frame, in order, then nothing."""

    def __init__(self, script: list[tuple[bool, str]]) -> None:
        self._script = list(script)
        self._current = (False, "")
        self.resets = 0

    def AcceptWaveform(self, data: bytes) -> bool:
        self._current = self._script.pop(0) if self._script else (False, "")
        return self._current[0]

    def Result(self) -> str:
        return json.dumps({"text": self._current[1]})

    def PartialResult(self) -> str:
        return json.dumps({"partial": self._current[1]})

    def Reset(self) -> None:
        self.resets += 1


class KaldiLoader:
    """Stands in for loading a Vosk model directory; records the path and phrase it was given."""

    def __init__(self, recogniser: FakeKaldiRecogniser, fail: Exception | None = None) -> None:
        self._recogniser = recogniser
        self._fail = fail
        self.loaded: list[tuple[Path, str]] = []

    def __call__(self, path: Path, phrase: str) -> FakeKaldiRecogniser:
        self.loaded.append((path, phrase))
        if self._fail is not None:
            raise self._fail
        return self._recogniser
