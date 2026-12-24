"""Acceptance tests for the wake-word loop (docs/PLAN.md, VOICE 13 and 15)."""

import asyncio
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.voice import COOLDOWN_SECS, Cleaned
from agentos.voice.audio import FRAME_MS, VoiceError, engine_failed
from agentos.voice.session import VoiceSession
from tests.support.logs import capturing
from tests.support.voice import (
    FakeAudioSource,
    FixedRecogniser,
    LiveAudioSource,
    ScriptedAudioSource,
    ScriptedWakeDetector,
    level_frame,
)

TONE = Path(__file__).resolve().parents[1] / "fixtures" / "voice" / "tone.wav"
COOLDOWN_FRAMES = round(COOLDOWN_SECS * 1000 / FRAME_MS)
SPEECH = 1000


def make(source: FakeAudioSource, recogniser: FixedRecogniser) -> VoiceSession:
    return VoiceSession(
        source,
        recogniser,
        engine="fake",
        max_utterance_secs=30,
        silence_stop_secs=0.1,  # five quiet frames
    )


def wake_all(voice: VoiceSession, detector: ScriptedWakeDetector) -> list[Cleaned]:
    heard: list[Cleaned] = []

    async def keep(cleaned: Cleaned) -> None:
        heard.append(cleaned)

    asyncio.run(voice.wake_loop(detector, keep))
    return heard


def utterance(first: int) -> list[bytes]:
    """Three frames of speech, each marked by its own level, then silence that ends it."""
    return [level_frame(first + i) for i in range(3)] + [level_frame(0)] * 5


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


@given(before=st.integers(0, 40), after=st.integers(1, 20))
@settings(max_examples=40, deadline=None)
def test_voice_13_nothing_before_or_at_the_wake_reaches_the_recogniser(
    before: int, after: int
) -> None:
    earlier = [level_frame(SPEECH + i) for i in range(before)]
    wake = level_frame(5000)
    spoken = [level_frame(8000 + i) for i in range(after)]
    source = ScriptedAudioSource([*earlier, wake, *spoken, *[level_frame(0)] * 5])
    recogniser = FixedRecogniser("hello")
    detector = ScriptedWakeDetector({before})
    heard = wake_all(make(source, recogniser), detector)
    assert heard == [Cleaned("hello", ())]
    assert detector.frames == [*earlier, wake]
    assert recogniser.frames == [*spoken, *[level_frame(0)] * 5]
    assert source.events == ["open", "close"]


def test_voice_13_the_wake_session_ends_on_silence_like_push_to_talk() -> None:
    source = ScriptedAudioSource([level_frame(0), *utterance(SPEECH), level_frame(SPEECH)])
    recogniser = FixedRecogniser("hi")
    wake_all(make(source, recogniser), ScriptedWakeDetector({0}))
    assert len(recogniser.frames) == 8


def test_voice_15_a_wake_with_no_speech_sends_nothing_and_skips_the_recogniser() -> None:
    source = ScriptedAudioSource([level_frame(SPEECH), *[level_frame(0)] * 10])
    recogniser = FixedRecogniser("hello")
    assert wake_all(make(source, recogniser), ScriptedWakeDetector({0})) == []
    assert recogniser.frames == []


@pytest.mark.parametrize(
    ("second_wake", "expected"), [(8 + COOLDOWN_FRAMES, 1), (9 + COOLDOWN_FRAMES, 2)]
)
def test_voice_15_a_wake_inside_the_cooldown_is_ignored_and_one_after_it_is_taken(
    second_wake: int, expected: int
) -> None:
    # the detector does not see the eight frames the first session used
    quiet = [level_frame(0)] * (second_wake - 8)
    frames = [level_frame(0), *utterance(SPEECH), *quiet, *utterance(SPEECH)]
    source = ScriptedAudioSource(frames)
    heard = wake_all(
        make(source, FixedRecogniser("hello")), ScriptedWakeDetector({0, second_wake - 8})
    )
    assert len(heard) == expected


def test_voice_10_esc_during_a_wake_session_sends_nothing_and_the_loop_can_still_stop() -> None:
    async def go() -> list[Cleaned]:
        heard: list[Cleaned] = []

        async def keep(cleaned: Cleaned) -> None:
            heard.append(cleaned)

        task = asyncio.create_task(voice.wake_loop(ScriptedWakeDetector({0}), keep))
        await settle()
        voice.cancel()
        await settle()
        voice.stop_wake()
        await task
        return heard

    source = LiveAudioSource(TONE)
    recogniser = FixedRecogniser("hello")
    voice = make(source, recogniser)
    assert asyncio.run(go()) == []
    assert recogniser.frames == []
    assert source.events == ["open", "close"]


def test_voice_13_stopping_the_loop_closes_the_microphone() -> None:
    async def go() -> None:
        task = asyncio.create_task(voice.wake_loop(ScriptedWakeDetector(set()), _ignore))
        await settle()
        assert source.events == ["open"]
        voice.stop_wake()
        await task

    source = LiveAudioSource(TONE)
    voice = make(source, FixedRecogniser("x"))
    asyncio.run(go())
    assert source.events == ["open", "close"]


def test_voice_13_cancelling_the_loop_closes_the_microphone() -> None:
    async def go() -> None:
        task = asyncio.create_task(voice.wake_loop(ScriptedWakeDetector(set()), _ignore))
        await settle()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    source = LiveAudioSource(TONE)
    voice = make(source, FixedRecogniser("x"))
    asyncio.run(go())
    assert source.events == ["open", "close"]


def test_voice_11_a_device_that_fails_while_waiting_closes_the_microphone_and_turns_voice_off() -> (
    None
):
    source = LiveAudioSource(TONE, fail_after=5)
    voice = make(source, FixedRecogniser("x"))
    with pytest.raises(VoiceError) as caught:
        asyncio.run(voice.wake_loop(ScriptedWakeDetector(set()), _ignore))
    assert str(caught.value) == str(engine_failed("OSError"))
    assert source.events == ["open", "close"]
    assert voice.off
    with pytest.raises(VoiceError):
        asyncio.run(voice.wake_loop(ScriptedWakeDetector(set()), _ignore))
    assert source.events == ["open", "close"]


def test_voice_11_an_engine_error_after_a_wake_ends_the_loop_with_one_plain_line() -> None:
    source = ScriptedAudioSource([level_frame(0), *utterance(SPEECH)])
    voice = make(source, FixedRecogniser(fail=RuntimeError("secret detail")))
    with pytest.raises(VoiceError) as caught:
        wake_all(voice, ScriptedWakeDetector({0}))
    assert "secret detail" not in str(caught.value)
    assert source.events == ["open", "close"]
    assert voice.off


def test_voice_8_a_microphone_that_will_not_open_turns_voice_off_in_the_wake_loop() -> None:
    refused = VoiceError("no")
    source = FakeAudioSource(TONE, fail=refused)
    voice = make(source, FixedRecogniser("x"))
    with pytest.raises(VoiceError) as caught:
        wake_all(voice, ScriptedWakeDetector(set()))
    assert caught.value is refused
    assert voice.off


def test_voice_8_wake_log_rows_hold_only_engine_durations_and_outcome() -> None:
    source = ScriptedAudioSource([level_frame(0), *utterance(SPEECH)])
    with capturing() as logs:
        wake_all(make(source, FixedRecogniser("my password is hunter2")), ScriptedWakeDetector({0}))
    rows = logs.named("voice")
    assert len(rows) == 1
    data = getattr(rows[0], "data")  # noqa: B009
    assert set(data) == {"engine", "duration_ms", "outcome"}
    assert data["outcome"] == "ok"
    assert "hunter2" not in " ".join(
        r.getMessage() + repr(getattr(r, "data", "")) for r in logs.records
    )


async def _ignore(_cleaned: Cleaned) -> None:
    return None
