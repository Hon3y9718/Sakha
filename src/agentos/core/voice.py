"""Voice, the pure part: listening states, the wake gate rule and cleaning what was heard.

Only the transcript ever leaves the voice code (invariant 6), and nothing before the wake word
or the key reaches the recogniser (invariant 7).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from agentos.core.escape import strip_hiding
from agentos.core.task import MAX_INPUT_BYTES

COOLDOWN_SECS = 2.0
WAKE_WINDOW_SECS = 2.0
DIDNT_CATCH = "didn't catch that"


class Phase(Enum):
    """What the voice code is doing."""

    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    WAKE_ARMED = "wake_armed"
    COOLDOWN = "cooldown"


@dataclass(frozen=True, slots=True)
class VoiceState:
    """A phase, and whether a listening session was started by the wake word."""

    phase: Phase = Phase.IDLE
    from_wake: bool = False

    @property
    def mic_open(self) -> bool:
        """Whether the microphone is open. Transcribing works on audio already taken."""
        return self.phase in (Phase.LISTENING, Phase.WAKE_ARMED, Phase.COOLDOWN)

    @property
    def indicator(self) -> str | None:
        """The words the chat shows, or None when voice is doing nothing."""
        match self.phase:
            case Phase.LISTENING:
                return "listening"
            case Phase.TRANSCRIBING:
                return "transcribing"
            case Phase.WAKE_ARMED | Phase.COOLDOWN:
                return "wake word on"
            case Phase.IDLE:
                return None


IDLE = VoiceState()


@dataclass(frozen=True, slots=True)
class Start:
    """The user pressed the key to talk."""


@dataclass(frozen=True, slots=True)
class Arm:
    """The user switched the wake word on."""


@dataclass(frozen=True, slots=True)
class Stop:
    """The user pressed the key again, or switched the wake word off."""


@dataclass(frozen=True, slots=True)
class Silence:
    """Silence lasted `silence_stop_secs`."""


@dataclass(frozen=True, slots=True)
class TimeLimit:
    """The utterance reached `max_utterance_secs`."""


@dataclass(frozen=True, slots=True)
class Cancel:
    """The user pressed Esc."""


@dataclass(frozen=True, slots=True)
class Error:
    """The microphone or the engine failed."""


@dataclass(frozen=True, slots=True)
class Exit:
    """The chat is closing."""


@dataclass(frozen=True, slots=True)
class WakeFired:
    """The detector heard the wake word."""


@dataclass(frozen=True, slots=True)
class Transcribed:
    """The recogniser finished."""


@dataclass(frozen=True, slots=True)
class CooldownOver:
    """`COOLDOWN_SECS` have passed since a wake session ended."""


type Event = (
    Start
    | Arm
    | Stop
    | Silence
    | TimeLimit
    | Cancel
    | Error
    | Exit
    | WakeFired
    | Transcribed
    | CooldownOver
)

_ARMED = VoiceState(Phase.WAKE_ARMED)
_COOLDOWN = VoiceState(Phase.COOLDOWN)


def next_state(state: VoiceState, event: Event) -> VoiceState:
    """The state after `event`. An event that means nothing in `state` changes nothing."""
    phase = state.phase
    if isinstance(event, Error | Exit):
        return IDLE
    if (isinstance(event, Cancel) and phase in (Phase.LISTENING, Phase.TRANSCRIBING)) or (
        isinstance(event, Transcribed) and phase is Phase.TRANSCRIBING
    ):
        return _COOLDOWN if state.from_wake else IDLE
    if isinstance(event, Stop | Silence | TimeLimit) and phase is Phase.LISTENING:
        return VoiceState(Phase.TRANSCRIBING, state.from_wake)
    if isinstance(event, Start | Arm) and phase is Phase.IDLE:
        return VoiceState(Phase.LISTENING) if isinstance(event, Start) else _ARMED
    if isinstance(event, Stop | Cancel) and phase in (Phase.WAKE_ARMED, Phase.COOLDOWN):
        return IDLE
    if isinstance(event, WakeFired) and phase is Phase.WAKE_ARMED:
        return VoiceState(Phase.LISTENING, from_wake=True)
    if isinstance(event, CooldownOver) and phase is Phase.COOLDOWN:
        return _ARMED
    return state


def limit_event(
    elapsed_secs: float,
    silent_secs: float,
    *,
    max_utterance_secs: float,
    silence_stop_secs: float,
) -> TimeLimit | Silence | None:
    """The event that ends listening by itself, if one is due. The time limit wins."""
    if elapsed_secs >= max_utterance_secs:
        return TimeLimit()
    if silent_secs >= silence_stop_secs:
        return Silence()
    return None


def reaches_recogniser(index: int, fired_at: int | None) -> bool:
    """Whether frame `index` may go to the recogniser, given the frame the wake word ended at.

    Nothing before the wake word fires, and not the wake word itself, is let through.
    """
    return fired_at is not None and index > fired_at


def rolling_window[T](frames: Sequence[T], frame_secs: float) -> Sequence[T]:
    """The latest frames that fit in `WAKE_WINDOW_SECS`: all the detector may hold."""
    most = int(WAKE_WINDOW_SECS / frame_secs + 1e-9)
    return frames[len(frames) - most :] if len(frames) > most else frames


@dataclass(frozen=True, slots=True)
class Cleaned:
    """A transcript ready to send (empty means nothing to send) and what to tell the user."""

    text: str
    notices: tuple[str, ...]


def clean_transcript(heard: str) -> Cleaned:
    """Cleans a transcript like typed text: no hidden characters, one space between words."""
    text, removed = strip_hiding(heard)
    text = " ".join(text.split())
    notices: list[str] = []
    if removed:
        notices.append(f"removed {removed} hidden characters from what was heard")
    if len(text.encode()) > MAX_INPUT_BYTES:
        text = text.encode()[:MAX_INPUT_BYTES].decode(errors="ignore").rstrip()
        notices.append("what was heard was too long and was cut")
    if not text:
        notices.append(DIDNT_CATCH)
    return Cleaned(text, tuple(notices))
