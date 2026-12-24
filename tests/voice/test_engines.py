"""Acceptance tests for the real microphone, speech-to-text and wake-word adapters (VOICE 5, 11)."""

import asyncio
import threading
from collections.abc import AsyncIterator
from pathlib import Path

import numpy as np
import pytest
from sounddevice import PortAudioError  # pyright: ignore[reportMissingTypeStubs]

from agentos.voice.audio import FRAME_BYTES, VoiceError
from agentos.voice.engines import MicrophoneSource, VoskWakeDetector, WhisperRecogniser
from tests.support.engines import (
    FakeKaldiRecogniser,
    FakeWhisperModel,
    KaldiLoader,
    StreamFactory,
    WhisperLoader,
)

FRAME = b"\x01\x00" * (FRAME_BYTES // 2)
SECRET = "SECRET-LIBRARY-TEXT"


async def collect(source: MicrophoneSource, count: int) -> list[bytes]:
    out: list[bytes] = []
    async for frame in source.frames():
        out.append(frame)
        if len(out) == count:
            break
    return out


def test_voice_5_microphone_gives_20ms_frames_and_closes_the_stream() -> None:
    async def run() -> tuple[list[bytes], list[str]]:
        factory = StreamFactory([FRAME] * 3)
        source = MicrophoneSource(stream_factory=factory)
        await source.open()
        got = await collect(source, 3)
        await source.close()
        assert factory.stream is not None
        return got, factory.stream.events

    got, events = asyncio.run(run())
    assert got == [FRAME] * 3
    assert all(len(f) == FRAME_BYTES == 640 for f in got)
    assert events == ["start", "stop", "close"]


def test_voice_5_frames_end_when_the_microphone_is_closed() -> None:
    async def run() -> list[bytes]:
        source = MicrophoneSource(stream_factory=StreamFactory([FRAME]))
        await source.open()
        await source.close()
        return [f async for f in source.frames()]

    assert asyncio.run(run()) == [FRAME]


def test_voice_11_a_refused_microphone_names_the_terminal_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    factory = StreamFactory([], fail=PortAudioError(SECRET, -9999))
    with pytest.raises(VoiceError) as raised:
        asyncio.run(MicrophoneSource(stream_factory=factory).open())
    assert "Privacy & Security, Microphone" in str(raised.value)
    assert "iTerm.app" in str(raised.value)
    assert SECRET not in str(raised.value)


def test_voice_11_a_refused_microphone_without_a_known_terminal_says_your_terminal_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TERM_PROGRAM", raising=False)
    factory = StreamFactory([], fail=PortAudioError(SECRET, -9999))
    with pytest.raises(VoiceError, match="your terminal app"):
        asyncio.run(MicrophoneSource(stream_factory=factory).open())


@pytest.mark.parametrize("error", [ValueError(SECRET), PortAudioError(SECRET, -9996)])
def test_voice_11_no_input_device_says_to_connect_one(error: Exception) -> None:
    with pytest.raises(VoiceError) as raised:
        asyncio.run(MicrophoneSource(stream_factory=StreamFactory([], fail=error)).open())
    assert str(raised.value) == (
        "There is no microphone to listen with. Connect one and try again."
    )


def test_voice_11_any_other_device_error_shows_only_its_class_name_and_closes_the_stream() -> None:
    factory = StreamFactory([], fail_on_start=PortAudioError(SECRET, -9985))
    with pytest.raises(VoiceError) as raised:
        asyncio.run(MicrophoneSource(stream_factory=factory).open())
    assert str(raised.value) == "Speech recognition failed: PortAudioError"
    assert factory.stream is not None
    assert factory.stream.events[-1] == "close"


async def frames_of(*frames: bytes) -> AsyncIterator[bytes]:
    for frame in frames:
        yield frame


def test_voice_5_recogniser_transcribes_in_english_from_a_local_model_file(
    tmp_path: Path,
) -> None:
    model_file = tmp_path / "ggml-base.en.bin"
    model_file.write_bytes(b"x")
    model = FakeWhisperModel([" hello ", "", " world"])
    loader = WhisperLoader(model)
    recogniser = WhisperRecogniser(model_file, load_model=loader)

    text = asyncio.run(recogniser.transcribe(frames_of(FRAME, FRAME)))

    assert text == "hello world"
    assert loader.loaded == [model_file]
    assert model.params["language"] == "en"
    assert model.params["translate"] is False
    audio = model.audio[0]
    assert audio.dtype == np.float32
    assert audio.shape == (FRAME_BYTES // 2 * 2,)
    assert float(audio[0]) == pytest.approx(1 / 32768)


def test_voice_5_recogniser_runs_the_engine_off_the_event_loop(tmp_path: Path) -> None:
    model_file = tmp_path / "m.bin"
    model_file.write_bytes(b"x")
    model = FakeWhisperModel([])
    recogniser = WhisperRecogniser(model_file, load_model=WhisperLoader(model))
    asyncio.run(recogniser.transcribe(frames_of(FRAME)))
    assert model.thread != 0
    assert model.thread != threading.get_ident()


def test_voice_11_a_missing_model_file_says_to_run_setup_and_loads_nothing(tmp_path: Path) -> None:
    loader = WhisperLoader(FakeWhisperModel([]))
    with pytest.raises(VoiceError, match=r"ggml-base\.en\.bin.*agentos voice setup"):
        WhisperRecogniser(tmp_path / "ggml-base.en.bin", load_model=loader)
    assert loader.loaded == []


def test_voice_11_a_model_name_is_never_accepted_in_place_of_a_file(tmp_path: Path) -> None:
    loader = WhisperLoader(FakeWhisperModel([]))
    with pytest.raises(VoiceError, match="not installed"):
        WhisperRecogniser(Path("base.en"), load_model=loader)
    assert loader.loaded == []


def test_voice_11_a_whisper_failure_shows_only_the_error_class(tmp_path: Path) -> None:
    model_file = tmp_path / "m.bin"
    model_file.write_bytes(b"x")
    loader = WhisperLoader(FakeWhisperModel([]), fail=RuntimeError(SECRET))
    recogniser = WhisperRecogniser(model_file, load_model=loader)
    with pytest.raises(VoiceError) as raised:
        asyncio.run(recogniser.transcribe(frames_of(FRAME)))
    assert str(raised.value) == "Speech recognition failed: RuntimeError"


PHRASE = "hey agent"


def detector(
    tmp_path: Path, script: list[tuple[bool, str]]
) -> tuple[VoskWakeDetector, KaldiLoader, FakeKaldiRecogniser]:
    fake = FakeKaldiRecogniser(script)
    loader = KaldiLoader(fake)
    return VoskWakeDetector(tmp_path, PHRASE, load_recogniser=loader), loader, fake


def test_voice_5_detector_loads_a_local_directory_with_the_phrase(tmp_path: Path) -> None:
    _, loader, _ = detector(tmp_path, [])
    assert loader.loaded == [(tmp_path, PHRASE)]


def test_voice_5_detector_fires_on_a_final_result_equal_to_the_phrase(tmp_path: Path) -> None:
    det, _, _ = detector(tmp_path, [(False, ""), (True, PHRASE)])
    assert [det.feed(FRAME), det.feed(FRAME)] == [False, True]


def test_voice_5_detector_fires_on_a_partial_result_and_then_resets(tmp_path: Path) -> None:
    det, _, fake = detector(tmp_path, [(False, PHRASE), (False, PHRASE)])
    assert det.feed(FRAME) is True
    assert fake.resets == 1


@pytest.mark.parametrize("heard", ["", "[unk]", "hey", "hey agent now", "agent"])
def test_voice_5_detector_ignores_anything_but_the_phrase(tmp_path: Path, heard: str) -> None:
    det, _, _ = detector(tmp_path, [(True, heard), (False, heard)])
    assert [det.feed(FRAME), det.feed(FRAME)] == [False, False]


def test_voice_11_a_missing_wake_model_directory_says_to_run_setup(tmp_path: Path) -> None:
    loader = KaldiLoader(FakeKaldiRecogniser([]))
    with pytest.raises(VoiceError, match=r"vosk-model.*agentos voice setup"):
        VoskWakeDetector(tmp_path / "vosk-model", PHRASE, load_recogniser=loader)
    assert loader.loaded == []


def test_voice_11_a_wake_engine_failure_shows_only_the_error_class(tmp_path: Path) -> None:
    loader = KaldiLoader(FakeKaldiRecogniser([]), fail=RuntimeError(SECRET))
    with pytest.raises(VoiceError) as raised:
        VoskWakeDetector(tmp_path, PHRASE, load_recogniser=loader)
    assert str(raised.value) == "Speech recognition failed: RuntimeError"
