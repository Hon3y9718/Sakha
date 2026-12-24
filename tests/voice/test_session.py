"""Acceptance tests for one push-to-talk turn (docs/PLAN.md, VOICE 3, 5, 8, 10, 11)."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from agentos.core.voice import DIDNT_CATCH, Cleaned
from agentos.voice.audio import (
    FRAME_MS,
    AudioSource,
    Recogniser,
    VoiceError,
    engine_failed,
    microphone_refused,
    model_missing,
    no_input_device,
)
from agentos.voice.session import VoiceSession
from tests.support.logs import capturing
from tests.support.voice import (
    FIXTURES,
    FakeAudioSource,
    FakeRecogniser,
    FixedRecogniser,
    LiveAudioSource,
    StuckRecogniser,
    audio_hash,
    read_frames,
)

PHRASE = FIXTURES / "phrase.wav"
TONE = FIXTURES / "tone.wav"
SILENCE = FIXTURES / "silence.wav"


def make(
    source: AudioSource, recogniser: Recogniser, max_secs: float = 30, silence_secs: float = 2
) -> VoiceSession:
    return VoiceSession(
        source,
        recogniser,
        engine="fake",
        max_utterance_secs=max_secs,
        silence_stop_secs=silence_secs,
    )


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def test_voice_3_spoken_phrase_becomes_text_and_the_microphone_is_closed() -> None:
    source = FakeAudioSource(PHRASE)
    heard = FakeRecogniser({audio_hash(read_frames(PHRASE)): "open my notes"})
    result = asyncio.run(make(source, heard).turn())
    assert result == Cleaned("open my notes", ())
    assert source.events == ["open", "close"]


def test_voice_3_microphone_is_closed_before_transcribing() -> None:
    source = FakeAudioSource(PHRASE)
    seen: list[list[str]] = []

    class Watching(FixedRecogniser):
        async def transcribe(self, frames: AsyncIterator[bytes]) -> str:
            seen.append(list(source.events))
            return await super().transcribe(frames)

    asyncio.run(make(source, Watching("x")).turn())
    assert seen == [["open", "close"]]


def test_voice_3_silence_ends_listening() -> None:
    source = LiveAudioSource(SILENCE)
    heard = FixedRecogniser("x")
    asyncio.run(make(source, heard, silence_secs=0.5).turn())
    assert len(heard.frames) * FRAME_MS == 500
    assert source.events == ["open", "close"]


def test_voice_3_the_time_limit_ends_listening_even_when_there_is_sound() -> None:
    heard = FixedRecogniser("x")
    asyncio.run(make(LiveAudioSource(TONE), heard, max_secs=1, silence_secs=0.5).turn())
    assert len(heard.frames) * FRAME_MS == 1000


def test_voice_3_speech_does_not_count_as_silence() -> None:
    heard = FixedRecogniser("x")
    asyncio.run(make(LiveAudioSource(PHRASE), heard, max_secs=0.5, silence_secs=0.3).turn())
    assert len(heard.frames) * FRAME_MS == 500


def test_voice_3_a_pause_in_speech_starts_the_silence_count_again() -> None:
    quiet = read_frames(SILENCE)[:15]
    loud = read_frames(TONE)[:5]

    class Gappy(FakeAudioSource):
        async def frames(self) -> AsyncIterator[bytes]:
            for frame in [*quiet, *loud, *quiet, *quiet]:
                yield frame

    heard = FixedRecogniser("x")
    asyncio.run(make(Gappy(PHRASE), heard, silence_secs=0.4).turn())
    assert len(heard.frames) == 15 + 5 + 20


def test_voice_3_a_quiet_frame_with_negative_samples_counts_as_silence() -> None:
    quiet = (-100).to_bytes(2, "little", signed=True) * (len(read_frames(SILENCE)[0]) // 2)

    class Hum(FakeAudioSource):
        async def frames(self) -> AsyncIterator[bytes]:
            for _ in range(50):
                yield quiet

    heard = FixedRecogniser("x")
    asyncio.run(make(Hum(PHRASE), heard, silence_secs=0.1).turn())
    assert len(heard.frames) == 5


def heard_frames(frame: bytes, silence_secs: float = 0.1, max_secs: float = 0.5) -> int:
    class Steady(FakeAudioSource):
        async def frames(self) -> AsyncIterator[bytes]:
            for _ in range(50):
                yield frame

    heard = FixedRecogniser("x")
    asyncio.run(make(Steady(PHRASE), heard, max_secs=max_secs, silence_secs=silence_secs).turn())
    return len(heard.frames)


def level(value: int, samples: int = 320) -> bytes:
    return value.to_bytes(2, "little", signed=True) * samples


def test_voice_3_a_level_just_under_the_threshold_is_silence_and_at_it_is_speech() -> None:
    assert heard_frames(level(299)) == 5
    assert heard_frames(level(300)) == 25


def test_voice_3_an_empty_frame_counts_as_silence() -> None:
    assert heard_frames(b"") == 5


def test_voice_3_a_frame_cut_mid_sample_still_counts_by_its_whole_samples() -> None:
    assert heard_frames(level(100) + b"\x01") == 5
    assert heard_frames(level(0, 280) + level(5000, 40) + b"\x01") == 25


def test_voice_3_the_user_stop_ends_listening_and_transcribes() -> None:
    async def go() -> Cleaned | None:
        voice = make(source, heard)
        task = asyncio.create_task(voice.turn())
        await settle()
        voice.stop()
        return await task

    source = LiveAudioSource(TONE)
    heard = FixedRecogniser("hello there")
    assert asyncio.run(go()) == Cleaned("hello there", ())
    assert heard.frames
    assert source.events == ["open", "close"]


def test_voice_10_cancel_while_listening_sends_nothing_and_drops_the_audio() -> None:
    async def go() -> Cleaned | None:
        voice = make(source, heard)
        task = asyncio.create_task(voice.turn())
        await settle()
        voice.cancel()
        return await task

    source = LiveAudioSource(TONE)
    heard = FixedRecogniser("never sent")
    assert asyncio.run(go()) is None
    assert heard.frames == []
    assert source.events == ["open", "close"]


def test_voice_10_cancel_while_transcribing_sends_nothing_and_stops_the_engine() -> None:
    async def go() -> Cleaned | None:
        voice = make(source, heard)
        task = asyncio.create_task(voice.turn())
        await heard.started.wait()
        voice.cancel()
        return await task

    source = FakeAudioSource(PHRASE)
    heard = StuckRecogniser()
    assert asyncio.run(go()) is None
    assert heard.cancelled
    assert source.events == ["open", "close"]


def test_voice_10_after_a_cancel_the_next_turn_works() -> None:
    async def go() -> Cleaned | None:
        voice = make(LiveAudioSource(TONE), FixedRecogniser("again"))
        task = asyncio.create_task(voice.turn())
        await settle()
        voice.cancel()
        assert await task is None
        assert not voice.off
        return await voice.turn()

    assert asyncio.run(go()) == Cleaned("again", ())


def test_voice_3_the_microphone_is_closed_when_the_program_cancels_the_turn() -> None:
    async def go() -> None:
        task = asyncio.create_task(make(source, FixedRecogniser("x")).turn())
        await settle()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    source = LiveAudioSource(TONE)
    asyncio.run(go())
    assert source.events == ["open", "close"]


def test_voice_5_only_the_cleaned_transcript_leaves_the_session() -> None:
    heard = FixedRecogniser("open\u200b  my   notes")
    result = asyncio.run(make(FakeAudioSource(PHRASE), heard).turn())
    assert isinstance(result, Cleaned)
    assert result.text == "open my notes"
    assert result.notices


def test_voice_5_nothing_heard_says_so_and_sends_nothing() -> None:
    result = asyncio.run(make(FakeAudioSource(PHRASE), FixedRecogniser("  ")).turn())
    assert result == Cleaned("", (DIDNT_CATCH,))


@pytest.mark.parametrize("error", [microphone_refused("iTerm"), no_input_device()])
def test_voice_11_a_microphone_that_will_not_open_shows_its_line_and_turns_voice_off(
    error: VoiceError,
) -> None:
    source = FakeAudioSource(PHRASE, fail=error)
    voice = make(source, FixedRecogniser("x"))
    with pytest.raises(VoiceError) as caught:
        asyncio.run(voice.turn())
    assert str(caught.value) == str(error)
    assert source.events[-1:] != ["open"]
    assert voice.off


def test_voice_11_a_missing_model_shows_its_line_and_turns_voice_off() -> None:
    error = model_missing("whisper-base")
    source = FakeAudioSource(PHRASE)
    voice = make(source, FixedRecogniser(fail=error))
    with pytest.raises(VoiceError) as caught:
        asyncio.run(voice.turn())
    assert str(caught.value) == str(error)
    assert source.events == ["open", "close"]
    assert voice.off


def test_voice_11_an_engine_error_shows_one_plain_line_without_its_detail() -> None:
    source = FakeAudioSource(PHRASE)
    voice = make(source, FixedRecogniser(fail=RuntimeError("secret detail /tmp/x")))
    with pytest.raises(VoiceError) as caught:
        asyncio.run(voice.turn())
    assert str(caught.value) == str(engine_failed("RuntimeError"))
    assert source.events == ["open", "close"]
    assert voice.off


def test_voice_11_a_device_that_fails_while_listening_closes_the_microphone() -> None:
    source = LiveAudioSource(TONE, fail_after=5)
    voice = make(source, FixedRecogniser("x"))
    with pytest.raises(VoiceError) as caught:
        asyncio.run(voice.turn())
    assert str(caught.value) == str(engine_failed("OSError"))
    assert source.events == ["open", "close"]
    assert voice.off


def test_voice_11_once_voice_is_off_later_turns_give_the_same_line_and_do_not_open() -> None:
    async def go() -> tuple[str, str]:
        voice = make(source, FixedRecogniser(fail=RuntimeError("x")))
        with pytest.raises(VoiceError) as first:
            await voice.turn()
        with pytest.raises(VoiceError) as second:
            await voice.turn()
        return str(first.value), str(second.value)

    source = FakeAudioSource(PHRASE)
    first, second = asyncio.run(go())
    assert first == second
    assert source.events == ["open", "close"]


def test_voice_8_a_turn_leaves_no_file_in_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(home)
    for fixture in (PHRASE, TONE):
        asyncio.run(make(FakeAudioSource(fixture), FixedRecogniser("hi"), max_secs=1).turn())
    failing = make(FakeAudioSource(PHRASE), FixedRecogniser(fail=RuntimeError("x")))
    with pytest.raises(VoiceError):
        asyncio.run(failing.turn())
    assert list(home.rglob("*")) == []
    assert os.listdir(tmp_path) == ["home"]


def test_voice_8_log_rows_hold_only_engine_durations_and_outcome(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with capturing() as logs, caplog.at_level(logging.DEBUG):
        asyncio.run(make(FakeAudioSource(PHRASE), FixedRecogniser("my password is hunter2")).turn())
    rows = logs.named("voice")
    assert len(rows) == 1
    data = getattr(rows[0], "data")  # noqa: B009
    assert set(data) == {"engine", "duration_ms", "outcome"}
    assert data["engine"] == "fake"
    assert data["outcome"] == "ok"
    assert isinstance(data["duration_ms"], int)
    assert 0 <= data["duration_ms"] < 10_000
    everything = " ".join(
        record.getMessage() + repr(getattr(record, "data", ""))
        for record in [*logs.records, *caplog.records]
    )
    assert "hunter2" not in everything


def test_voice_8_the_log_row_says_cancelled_and_failed() -> None:
    async def cancelled() -> None:
        voice = make(FakeAudioSource(PHRASE), stuck)
        task = asyncio.create_task(voice.turn())
        await stuck.started.wait()
        voice.cancel()
        await task

    stuck = StuckRecogniser()
    with capturing() as logs:
        asyncio.run(cancelled())
        failing = make(FakeAudioSource(PHRASE), FixedRecogniser(fail=RuntimeError("x")))
        with pytest.raises(VoiceError):
            asyncio.run(failing.turn())
    outcomes = [getattr(row, "data")["outcome"] for row in logs.named("voice")]  # noqa: B009
    assert outcomes == ["cancelled", "failed"]
