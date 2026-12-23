"""Acceptance tests for the pure voice logic (docs/PLAN.md, VOICE 3, 4, 6, 10, 13, 15)."""

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.task import MAX_INPUT_BYTES
from agentos.core.voice import (
    COOLDOWN_SECS,
    DIDNT_CATCH,
    IDLE,
    WAKE_WINDOW_SECS,
    Arm,
    Cancel,
    CooldownOver,
    Error,
    Event,
    Exit,
    Silence,
    Start,
    Stop,
    TimeLimit,
    Transcribed,
    VoiceState,
    WakeFired,
    clean_transcript,
    limit_event,
    next_state,
    reaches_recogniser,
    rolling_window,
)

EVENTS: list[Event] = [
    Start(),
    Stop(),
    Silence(),
    TimeLimit(),
    Cancel(),
    Error(),
    Exit(),
    Arm(),
    WakeFired(),
    Transcribed(),
    CooldownOver(),
]
events = st.lists(st.sampled_from(EVENTS), max_size=40)


def run(sequence: list[Event]) -> list[VoiceState]:
    states = [IDLE]
    for event in sequence:
        states.append(next_state(states[-1], event))
    return states


def in_wake_mode(state: VoiceState) -> bool:
    return state.from_wake or state.indicator == "wake word on"


# VOICE 4


@given(events)
def test_voice_4_mic_never_open_while_indicator_says_otherwise(sequence: list[Event]) -> None:
    for state in run(sequence):
        assert state.mic_open == (state.indicator in ("listening", "wake word on"))


def test_voice_4_the_indicator_words_follow_the_session() -> None:
    listening = next_state(IDLE, Start())
    assert listening.indicator == "listening"
    transcribing = next_state(listening, Stop())
    assert transcribing.indicator == "transcribing"
    assert next_state(transcribing, Transcribed()) == IDLE
    assert IDLE.indicator is None
    assert next_state(IDLE, Arm()).indicator == "wake word on"


# VOICE 3, 10


@given(events, st.sampled_from([Stop(), Silence(), TimeLimit(), Cancel(), Error(), Exit()]))
def test_voice_3_mic_is_closed_after_stop_silence_time_limit_cancel_error_and_exit(
    prefix: list[Event], ender: Event
) -> None:
    # With the wake word the detector's mic stays on, so only push-to-talk is checked here.
    before = run(prefix)[-1]
    if not in_wake_mode(before):
        assert not next_state(before, ender).mic_open


@given(events, st.sampled_from([Error(), Exit()]))
def test_voice_3_error_and_exit_close_the_mic_from_anywhere_even_with_the_wake_word(
    prefix: list[Event], ender: Event
) -> None:
    assert next_state(run(prefix)[-1], ender) == IDLE


def test_voice_10_cancel_while_listening_or_transcribing_goes_back_to_idle() -> None:
    listening = next_state(IDLE, Start())
    assert next_state(listening, Cancel()) == IDLE
    assert next_state(next_state(listening, Stop()), Cancel()) == IDLE


def test_voice_3_a_second_start_while_listening_changes_nothing_and_stray_events_are_ignored() -> (
    None
):
    listening = next_state(IDLE, Start())
    assert next_state(listening, Start()) == listening
    assert next_state(IDLE, Transcribed()) == IDLE
    assert next_state(IDLE, Stop()) == IDLE


def test_voice_3_while_transcribing_only_the_result_cancel_error_and_exit_matter() -> None:
    transcribing = next_state(next_state(IDLE, Start()), Stop())
    for event in [Start(), Arm(), Stop(), Silence(), TimeLimit(), WakeFired(), CooldownOver()]:
        assert next_state(transcribing, event) == transcribing
    assert next_state(next_state(IDLE, Start()), Transcribed()).indicator == "listening"


def test_voice_3_only_start_and_arm_open_the_mic_from_idle() -> None:
    for event in EVENTS:
        assert next_state(IDLE, event).mic_open == isinstance(event, Start | Arm)


# VOICE 13, 15


def test_voice_15_a_wake_session_ends_in_a_cooldown_that_ignores_another_wake() -> None:
    armed = next_state(IDLE, Arm())
    session = next_state(armed, WakeFired())
    assert session.indicator == "listening"
    cooldown = next_state(next_state(session, Silence()), Transcribed())
    assert cooldown.indicator == "wake word on"
    assert next_state(cooldown, WakeFired()) == cooldown
    assert next_state(cooldown, CooldownOver()) == armed
    assert COOLDOWN_SECS == 2


def test_voice_15_a_cancelled_wake_session_also_cools_down_and_stop_turns_the_wake_word_off() -> (
    None
):
    armed = next_state(IDLE, Arm())
    session = next_state(armed, WakeFired())
    ended = next_state(next_state(session, Silence()), Transcribed())
    assert next_state(session, Cancel()) == ended
    assert next_state(armed, Stop()) == IDLE
    assert next_state(ended, Stop()) == IDLE


def test_voice_13_a_wake_without_the_wake_word_armed_does_nothing() -> None:
    assert next_state(IDLE, WakeFired()) == IDLE
    listening = next_state(IDLE, Start())
    assert next_state(listening, WakeFired()) == listening


# Limits


def test_voice_3_listening_stops_by_itself_on_silence_or_at_the_time_limit() -> None:
    def check(elapsed: float, silent: float) -> Event | None:
        return limit_event(elapsed, silent, max_utterance_secs=30, silence_stop_secs=2)

    assert check(1.0, 0.5) is None
    assert check(29.9, 1.9) is None
    assert check(1.0, 2.0) == Silence()
    assert check(30.0, 0.0) == TimeLimit()
    assert check(30.0, 5.0) == TimeLimit()


# VOICE 13


@given(
    st.integers(min_value=0, max_value=1000),
    st.one_of(st.none(), st.integers(min_value=0, max_value=1000)),
)
def test_voice_13_no_frame_before_the_wake_or_in_the_wake_word_reaches_the_recogniser(
    index: int, fired_at: int | None
) -> None:
    assert reaches_recogniser(index, fired_at) == (fired_at is not None and index > fired_at)


@given(
    st.lists(st.integers(), max_size=500),
    st.sampled_from([0.01, 0.02, 0.03, 0.1, 0.5]),
)
def test_voice_13_the_wake_window_is_the_latest_frames_and_at_most_two_seconds(
    frames: list[int], frame_secs: float
) -> None:
    window = rolling_window(frames, frame_secs)
    assert len(window) * frame_secs <= WAKE_WINDOW_SECS + 1e-9
    assert window == frames[len(frames) - len(window) :]
    if len(window) < len(frames):
        assert (len(window) + 1) * frame_secs > WAKE_WINDOW_SECS


# VOICE 6


def test_voice_6_hidden_characters_are_removed_with_a_notice() -> None:
    cleaned = clean_transcript("open‮ my​ notes\x07")
    assert cleaned.text == "open my notes"
    assert len(cleaned.notices) == 1
    assert "3" in cleaned.notices[0]


def test_voice_6_runs_of_spaces_are_joined_with_nothing_to_report() -> None:
    cleaned = clean_transcript("  open   my \t notes \n")
    assert cleaned.text == "open my notes"
    assert cleaned.notices == ()


def test_voice_6_a_long_transcript_is_cut_at_the_task_input_limit_with_a_notice() -> None:
    cut = clean_transcript("a" + "é" * MAX_INPUT_BYTES)  # the limit falls inside a character
    assert MAX_INPUT_BYTES - 2 <= len(cut.text.encode()) <= MAX_INPUT_BYTES
    assert len(cut.notices) == 1
    spaced = clean_transcript("a" * (MAX_INPUT_BYTES - 1) + " bbb")
    assert spaced.text == "a" * (MAX_INPUT_BYTES - 1)
    exact = clean_transcript("a" * MAX_INPUT_BYTES)
    assert len(exact.text) == MAX_INPUT_BYTES
    assert exact.notices == ()


def test_voice_6_an_empty_transcript_says_it_did_not_catch_that_and_sends_nothing() -> None:
    for heard in ["", "   ", "​\x00 ‮"]:
        cleaned = clean_transcript(heard)
        assert cleaned.text == ""
        assert DIDNT_CATCH in cleaned.notices


@given(st.text())
def test_voice_6_cleaned_text_is_plain_and_within_the_limit(heard: str) -> None:
    cleaned = clean_transcript(heard)
    assert cleaned.text == " ".join(cleaned.text.split())
    assert len(cleaned.text.encode()) <= MAX_INPUT_BYTES
    assert (cleaned.text == "") == (DIDNT_CATCH in cleaned.notices)
