"""The real microphone, speech-to-text and wake-word engines behind the audio interfaces.

Each takes its library object from a factory, so tests use recorded fakes. Models load only
from a local path: a name or language would make the library download it.
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import sounddevice  # pyright: ignore[reportMissingTypeStubs]
import vosk  # pyright: ignore[reportMissingTypeStubs]
from numpy.typing import NDArray
from pywhispercpp.model import Model

from agentos.voice.audio import (
    FRAME_MS,
    SAMPLE_RATE,
    VoiceError,
    engine_failed,
    microphone_refused,
    model_missing,
    no_input_device,
)

_FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
_PA_UNANTICIPATED_HOST_ERROR = -9999  # what macOS gives when the microphone is not allowed
_PA_INVALID_DEVICE = -9996


class Stream(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


def _open_input_stream(on_frame: Callable[[bytes], None]) -> Stream:
    sounddevice.query_devices(kind="input")  # pyright: ignore[reportUnknownMemberType]  # raises when there is no input device

    def callback(indata: bytes, frames: int, time: object, status: object) -> None:
        on_frame(bytes(indata))

    return sounddevice.RawInputStream(  # pyright: ignore[reportUnknownMemberType]
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=_FRAME_SAMPLES,
        callback=callback,  # pyright: ignore[reportArgumentType]
    )


def _device_error(error: Exception) -> VoiceError:
    code = (
        error.args[1]
        if isinstance(error, sounddevice.PortAudioError) and len(error.args) > 1
        else None
    )
    if code == _PA_UNANTICIPATED_HOST_ERROR:
        return microphone_refused(os.environ.get("TERM_PROGRAM") or "your terminal app")
    if code == _PA_INVALID_DEVICE or isinstance(error, ValueError):
        return no_input_device()
    return engine_failed(type(error).__name__)


class MicrophoneSource:
    """The default microphone, opened only between `open()` and `close()`."""

    def __init__(
        self, stream_factory: Callable[[Callable[[bytes], None]], Stream] = _open_input_stream
    ) -> None:
        self._factory = stream_factory
        self._stream: Stream | None = None
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    async def open(self) -> None:
        loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        queue = self._queue

        def on_frame(frame: bytes) -> None:  # runs on the audio device's thread
            loop.call_soon_threadsafe(queue.put_nowait, frame)

        def start() -> Stream:
            stream = self._factory(on_frame)
            try:
                stream.start()
            except Exception:
                stream.close()
                raise
            return stream

        try:
            self._stream = await asyncio.to_thread(start)
        except Exception as error:  # noqa: BLE001 - library errors are shown by class name only
            raise _device_error(error) from None

    async def frames(self) -> AsyncIterator[bytes]:
        while (frame := await self._queue.get()) is not None:
            yield frame

    async def close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        asyncio.get_running_loop().call_soon(self._queue.put_nowait, None)  # after queued frames


class WhisperModel(Protocol):
    def transcribe(self, media: NDArray[np.float32], **params: object) -> Sequence[SegmentLike]: ...


class SegmentLike(Protocol):
    @property
    def text(self) -> str: ...


def _load_whisper(path: Path) -> WhisperModel:
    return Model(  # pyright: ignore[reportReturnType]
        str(path.resolve()),
        redirect_whispercpp_logs_to=None,
        print_progress=False,
        print_realtime=False,
        print_timestamps=False,
        print_special=False,
    )


class WhisperRecogniser:
    """Speech to text with whisper.cpp from a model file on disk, off the event loop."""

    def __init__(
        self, model_file: Path, load_model: Callable[[Path], WhisperModel] = _load_whisper
    ) -> None:
        if not model_file.is_file():
            raise model_missing(model_file.name)
        self._path = model_file
        self._load = load_model
        self._model: WhisperModel | None = None

    def _run(self, audio: NDArray[np.float32]) -> str:
        if self._model is None:
            self._model = self._load(self._path)
        segments = self._model.transcribe(audio, language="en", translate=False)
        return " ".join(s.text.strip() for s in segments if s.text.strip())

    async def transcribe(self, frames: AsyncIterator[bytes]) -> str:
        pcm = b"".join([frame async for frame in frames])
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        try:
            return await asyncio.to_thread(self._run, audio)
        except Exception as error:  # noqa: BLE001 - library errors are shown by class name only
            raise engine_failed(type(error).__name__) from None


class KaldiRecogniser(Protocol):
    def AcceptWaveform(self, data: bytes) -> bool: ...

    def Result(self) -> str: ...

    def PartialResult(self) -> str: ...

    def Reset(self) -> None: ...


def _load_vosk(path: Path, phrase: str) -> KaldiRecogniser:
    vosk.SetLogLevel(-1)  # pyright: ignore[reportUnknownMemberType]
    model = vosk.Model(model_path=str(path))  # pyright: ignore[reportUnknownMemberType]
    grammar = json.dumps([phrase, "[unk]"])
    return vosk.KaldiRecognizer(model, SAMPLE_RATE, grammar)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]


class VoskWakeDetector:
    """Hears the wake phrase with Vosk, from a model directory on disk."""

    def __init__(
        self,
        model_dir: Path,
        phrase: str,
        load_recogniser: Callable[[Path, str], KaldiRecogniser] = _load_vosk,
    ) -> None:
        if not model_dir.is_dir():
            raise model_missing(model_dir.name)
        self._phrase = phrase.lower()
        try:
            self._recogniser = load_recogniser(model_dir, self._phrase)
        except Exception as error:  # noqa: BLE001 - library errors are shown by class name only
            raise engine_failed(type(error).__name__) from None

    def feed(self, frame: bytes) -> bool:
        if self._recogniser.AcceptWaveform(frame):
            heard = json.loads(self._recogniser.Result()).get("text")
        else:
            heard = json.loads(self._recogniser.PartialResult()).get("partial")
        if heard != self._phrase:
            return False
        self._recogniser.Reset()
        return True
