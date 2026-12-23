"""The audio interfaces and the plain line shown for each way voice input can fail."""

from collections.abc import AsyncIterator
from typing import Protocol

from agentos.core.escape import escape_for_display

SAMPLE_RATE = 16000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # 16-bit mono


class VoiceError(Exception):
    """Voice input failed; the message is one plain line for the user."""


class AudioSource(Protocol):
    """A microphone: fixed 20 ms frames of 16 kHz mono 16-bit PCM."""

    async def open(self) -> None: ...

    def frames(self) -> AsyncIterator[bytes]: ...

    async def close(self) -> None: ...


class Recogniser(Protocol):
    """Turns a stream of frames into the text that was said."""

    async def transcribe(self, frames: AsyncIterator[bytes]) -> str: ...


class WakeDetector(Protocol):
    """Looks at one frame at a time and says whether the wake word was just heard."""

    def feed(self, frame: bytes) -> bool: ...


def microphone_refused(terminal_app: str) -> VoiceError:
    app = escape_for_display(terminal_app)
    return VoiceError(
        f"The microphone is blocked. Open System Settings, Privacy & Security, Microphone "
        f"and allow {app}."
    )


def no_input_device() -> VoiceError:
    return VoiceError("There is no microphone to listen with. Connect one and try again.")


def model_missing(name: str) -> VoiceError:
    return VoiceError(
        f"The speech model {escape_for_display(name)} is not installed. Run `agentos voice setup`."
    )


def engine_failed(detail: str) -> VoiceError:
    return VoiceError(f"Speech recognition failed: {escape_for_display(detail)}")
