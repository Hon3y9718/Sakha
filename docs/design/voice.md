# Voice

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence. Criteria: PLAN,
Voice (VOICE 1-17). Status: proposed 2026-12-23, waiting for approval; engine choices are open
questions for the user (PLAN, Voice, questions 1-9).

## What it is
- On the Mac, in the chat: push-to-talk first, then a wake word. Speech becomes text on the
  device; from then on a spoken command is a typed one (same task, gate, approvals, audit,
  redaction). The task's origin says it was spoken (`Channel.VOICE`).
- The phone does its own speech-to-text and sends text (step 10). The headless server has no
  microphone and no voice. Windows and Linux desktop come in v2.

## The rules it keeps
- **Text only to the brain (invariant 6).** Audio flows microphone -> recogniser on the device.
  Only the transcript leaves `agentos.voice`. The voice package never imports `models`,
  `store` or an HTTP package (architecture test) and a voice turn works with sockets blocked.
- **Nothing before the trigger (invariant 7).** With push-to-talk the microphone is closed
  until the key. With the wake word, the detector sees a rolling window of at most 2 s in
  memory; nothing from before the wake, nor the wake word itself, reaches the recogniser,
  a log or a file.
- **Speech never approves (invariants 2 and 8).** A transcript goes to the input box, never to
  an approval dialog. There is no voice approval channel. Anyone in the room, a video or a
  call can speak, and a voice is not proof of the user.
- **Audit (invariant 3).** A spoken command is a task like any other and is audited the same
  way, marked as spoken. Model downloads are audited. Audio is never in the audit log.
- **Audio is not kept.** Buffers live in memory and are dropped after transcription, cancel,
  error or exit. Logs hold engine name, durations and outcome only, never text or audio.
- **Visible and optional.** Voice is off by default. When the microphone is open the chat says
  so in words ("listening", "transcribing", "wake word on") and plays a short sound. Every
  voice action has a keyboard equivalent.

## Parts
- `agentos.core.voice`: pure state machine (idle, listening, transcribing, wake-armed,
  cooldown), limits (`max_utterance_secs`, `silence_stop_secs`, 2 s cooldown), the wake gate
  rule, transcript cleaning.
- `agentos.voice.audio`: protocols `AudioSource` (open, frames, close), `Recogniser`
  (frames -> text), `WakeDetector` (frame -> fired), and the adapters for the chosen engines.
- `agentos.voice.session`: async wiring of source, wake detector and recogniser; owns the
  buffers and drops them.
- `agentos.voice.setup`: `agentos voice setup` downloads pinned models into `<home>/voice/`
  (0700) after a yes on screen, checks SHA-256, deletes on mismatch.
- `agentos.cli.voice`: the key, the indicator, `/voice`, the wake countdown.

## Push-to-talk in a terminal
A terminal never reports a key being released, so push-to-talk is press to start, press to
stop, with auto-stop on silence and at the time limit. A true hold-to-talk key outside the
terminal needs macOS Input Monitoring permission and a native helper, and is out of scope.

## Microphone permission
macOS grants the microphone to the terminal app that runs AgentOS, not to AgentOS. A refusal is
shown as one line naming System Settings, Privacy & Security, Microphone. A signed helper that
owns the permission may come with step 8's native work.

## Engines (open, see PLAN questions 1-3)
- Speech-to-text, recommended: local Whisper through the whisper.cpp binding (MIT), English
  `base.en` model. Not `faster-whisper`: its audio dependency bundles LGPL FFmpeg (rule 13).
- Wake word, recommended: Vosk small English model (Apache-2.0) in keyword mode. Not
  openWakeWord's bundled models (CC BY-NC-SA) and not Porcupine (account, key, server calls).
- Microphone: `sounddevice` (MIT, with PortAudio, MIT).
- Every package passes `scripts/check_licenses.py` before it is added; every model is pinned
  by host and SHA-256.

## Testing
No microphone in ordinary tests. Fixtures in `tests/fixtures/voice/` (16 kHz mono WAV:
silence, tone, noise, a phrase made with macOS `say`, marker frames). Fakes for the source,
recogniser and wake detector record what they get; the clock is the existing fake. Property
tests for the state machine, the wake gate and approval isolation. Real engines only in
`live` tests run by hand.
