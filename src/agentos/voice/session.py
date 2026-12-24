"""Push-to-talk turns and the wake-word loop: microphone to text, all in memory, on the device.

Only the cleaned transcript leaves (invariant 6). Audio is never written anywhere, and the
microphone is closed as soon as listening ends, however it ends (invariant 7).
"""

from __future__ import annotations

import array
import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable

from agentos.core.logctx import log_event
from agentos.core.voice import (
    COOLDOWN_SECS,
    IDLE,
    Arm,
    Cancel,
    Cleaned,
    Phase,
    Start,
    Stop,
    VoiceState,
    WakeFired,
    clean_transcript,
    limit_event,
    next_state,
)
from agentos.voice.audio import (
    FRAME_MS,
    AudioSource,
    Recogniser,
    VoiceError,
    WakeDetector,
    engine_failed,
)

_events = logging.getLogger("agentos.events")  # what the log table records
_FRAME_SECS = FRAME_MS / 1000
_QUIET_RMS = 300  # a 16-bit frame quieter than this counts as silence


def _is_quiet(frame: bytes) -> bool:
    samples = array.array("h", frame[: len(frame) // 2 * 2])
    if not samples:
        return True
    return math.sqrt(sum(s * s for s in samples) / len(samples)) < _QUIET_RMS


async def _replay(frames: list[bytes]) -> AsyncIterator[bytes]:
    for frame in frames:
        yield frame


class VoiceSession:
    """Runs push-to-talk turns and the wake-word loop. After a failure voice stays off."""

    def __init__(
        self,
        source: AudioSource,
        recogniser: Recogniser,
        *,
        engine: str,
        max_utterance_secs: float,
        silence_stop_secs: float,
    ) -> None:
        self._source = source
        self._recogniser = recogniser
        self._engine = engine
        self._max_secs = max_utterance_secs
        self._silence_secs = silence_stop_secs
        self._stop = asyncio.Event()
        self._cancel = asyncio.Event()
        self._wake_off = asyncio.Event()
        self._failure: VoiceError | None = None

    @property
    def off(self) -> bool:
        """Whether a failure has switched voice off for this session."""
        return self._failure is not None

    def stop(self) -> None:
        """The user pressed the key again: stop listening and transcribe what was heard."""
        self._stop.set()

    def cancel(self) -> None:
        """The user pressed Esc: stop, drop the audio and send nothing."""
        self._cancel.set()

    async def turn(self) -> Cleaned | None:
        """Listens until stop, silence or the time limit; None if cancelled.

        Raises `VoiceError` with a plain line if voice fails, and then refuses every later turn.
        """
        return await self._run(self._hear)

    def stop_wake(self) -> None:
        """Ends the wake loop at the next frame. Cancelling the loop's task ends it at once."""
        self._wake_off.set()

    async def wake_loop(
        self, detector: WakeDetector, on_heard: Callable[[Cleaned], Awaitable[None]]
    ) -> None:
        """Listens for the wake word until `stop_wake` or cancellation; closes the microphone then.

        Frames before the wake word go only to the detector and are dropped at once. After it
        fires, a session runs like a push-to-talk turn and its transcript goes to `on_heard`.
        A wake with no speech sends nothing, and the detector is ignored for `COOLDOWN_SECS`
        after each session. Raises `VoiceError` if voice fails, and then refuses to start again.
        """
        if self._failure is not None:
            raise self._failure
        self._wake_off.clear()
        cooldown_frames = round(COOLDOWN_SECS / _FRAME_SECS)
        skip = 0
        try:
            await self._source.open()
            frames = self._source.frames()
            async for frame in frames:
                if self._wake_off.is_set():
                    break
                fired = detector.feed(frame)
                if skip:
                    skip -= 1
                elif fired:
                    state = next_state(next_state(IDLE, Arm()), WakeFired())
                    heard = await self._run(lambda s=state: self._wake_hear(frames, s))
                    if heard is not None:
                        await on_heard(heard)
                    skip = cooldown_frames
        except VoiceError as error:
            self._failure = error
            raise
        except Exception as error:  # noqa: BLE001 - any device error becomes one line
            self._failure = engine_failed(type(error).__name__)
            raise self._failure from None
        finally:
            await self._source.close()

    async def _run(self, hear: Callable[[], Awaitable[str | None]]) -> Cleaned | None:
        """One logged turn around `hear`; any failure turns voice off."""
        if self._failure is not None:
            raise self._failure
        self._stop.clear()
        self._cancel.clear()
        began = time.monotonic()
        outcome = "failed"
        try:
            heard = await hear()
            outcome = "ok" if heard is not None else "cancelled"
            return None if heard is None else clean_transcript(heard)
        except VoiceError as error:
            self._failure = error
            raise
        except Exception as error:  # noqa: BLE001 - any engine or device error becomes one line
            self._failure = engine_failed(type(error).__name__)
            raise self._failure from None
        finally:
            log_event(
                _events,
                "voice",
                engine=self._engine,
                duration_ms=round((time.monotonic() - began) * 1000),
                outcome=outcome,
            )

    async def _hear(self) -> str | None:
        frames: list[bytes] = []
        try:
            try:
                await self._source.open()
                state = await self._listen(self._source.frames(), frames, next_state(IDLE, Start()))
            finally:
                await self._source.close()
            if state.phase is not Phase.TRANSCRIBING:
                return None
            return await self._transcribe(frames)
        finally:
            frames.clear()

    async def _wake_hear(self, source: AsyncIterator[bytes], state: VoiceState) -> str | None:
        """Hears what follows a wake word; None if cancelled or nobody spoke (nothing is sent)."""
        frames: list[bytes] = []
        try:
            state = await self._listen(source, frames, state)
            if state.phase is not Phase.TRANSCRIBING or all(_is_quiet(f) for f in frames):
                return None
            return await self._transcribe(frames)
        finally:
            frames.clear()

    async def _listen(
        self, source: AsyncIterator[bytes], frames: list[bytes], state: VoiceState
    ) -> VoiceState:
        """Collects frames until something ends listening; returns the state that results."""
        silent = 0
        async for frame in source:
            if self._cancel.is_set():
                return next_state(state, Cancel())
            if self._stop.is_set():
                break
            frames.append(frame)
            silent = silent + 1 if _is_quiet(frame) else 0
            due = limit_event(
                len(frames) * _FRAME_SECS,
                silent * _FRAME_SECS,
                max_utterance_secs=self._max_secs,
                silence_stop_secs=self._silence_secs,
            )
            if due is not None:
                return next_state(state, due)
        return next_state(state, Stop())

    async def _transcribe(self, frames: list[bytes]) -> str | None:
        work = asyncio.ensure_future(self._recogniser.transcribe(_replay(frames)))
        cancelled = asyncio.ensure_future(self._cancel.wait())
        try:
            await asyncio.wait({work, cancelled}, return_when=asyncio.FIRST_COMPLETED)
            if self._cancel.is_set():
                return None
            return work.result()
        finally:
            work.cancel()
            cancelled.cancel()
            await asyncio.gather(work, cancelled, return_exceptions=True)
