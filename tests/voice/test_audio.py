"""Acceptance tests for the voice interfaces and their test fakes (docs/PLAN.md, VOICE 11)."""

import asyncio
import socket

import pytest

from agentos.voice.audio import (
    VoiceError,
    engine_failed,
    microphone_refused,
    model_missing,
    no_input_device,
)
from tests.support.voice import (
    FIXTURES,
    FakeAudioSource,
    FakeRecogniser,
    FakeWakeDetector,
    audio_hash,
    read_frames,
)


def test_voice_11_refused_microphone_names_system_settings() -> None:
    line = str(microphone_refused("iTerm"))
    assert "System Settings" in line
    assert "Privacy & Security" in line
    assert "Microphone" in line
    assert "iTerm" in line


def test_voice_11_no_input_device_says_so() -> None:
    assert "no microphone" in str(no_input_device()).lower()


def test_voice_11_missing_model_says_to_run_setup() -> None:
    assert "agentos voice setup" in str(model_missing("whisper-base"))


def test_voice_11_engine_error_hides_control_characters() -> None:
    line = str(engine_failed("bad\x1b[31m\ninput"))
    assert "\x1b" not in line
    assert "\n" not in line
    assert "bad" in line


def test_voice_11_every_failure_is_a_voice_error_in_one_line() -> None:
    errors = [microphone_refused("Terminal"), no_input_device(), model_missing("m")]
    assert all(isinstance(e, VoiceError) and "\n" not in str(e) for e in errors)


def test_voice_11_fake_source_replays_20ms_frames_and_records_open_and_close() -> None:
    async def run() -> list[bytes]:
        source = FakeAudioSource(FIXTURES / "silence.wav")
        await source.open()
        frames = [frame async for frame in source.frames()]
        await source.close()
        assert source.events == ["open", "close"]
        return frames

    frames = asyncio.run(run())
    assert len(frames) == 50
    assert {len(frame) for frame in frames} == {640}


def test_voice_11_fake_source_can_refuse_to_open() -> None:
    source = FakeAudioSource(FIXTURES / "silence.wav", fail=microphone_refused("Terminal"))
    with pytest.raises(VoiceError, match="System Settings"):
        asyncio.run(source.open())
    assert source.events == []


def test_voice_11_fake_recogniser_maps_audio_to_text_and_records_frames() -> None:
    frames = read_frames(FIXTURES / "phrase.wav")
    recogniser = FakeRecogniser({audio_hash(frames): "open my notes"})

    async def feed():
        for frame in frames:
            yield frame

    assert asyncio.run(recogniser.transcribe(feed())) == "open my notes"
    assert recogniser.frames == frames


def test_voice_11_fake_wake_detector_fires_at_the_scripted_frame() -> None:
    detector = FakeWakeDetector(fire_at=3)
    fired = [detector.feed(b"\x00" * 640) for _ in range(5)]
    assert fired == [False, False, False, True, False]


def test_voice_11_marker_frames_carry_their_index() -> None:
    frames = read_frames(FIXTURES / "markers.wav")
    assert len(frames) == 100
    assert frames[6][:2] == (7).to_bytes(2, "little")
    assert frames[6] == frames[6][:2] * 320


def test_voice_11_network_sockets_are_blocked_in_voice_tests() -> None:
    with pytest.raises(OSError, match="blocked"):
        socket.create_connection(("example.com", 80))
    with pytest.raises(OSError, match="blocked"):
        socket.socket().connect(("127.0.0.1", 9))
