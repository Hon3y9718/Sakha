# State: voice (step 9)

PM notes for the `voice` branch until the plan integration lands in `cli`. Item numbers are the
plan's own (44-51, `origin/plan-voice`); they change after the integration.

## Items

| Item | Branch | Status |
|---|---|---|
| 44 core logic and config | voice-core | merged, PR #41 |
| 45a protocols, error lines, test fakes and fixtures | voice-audio | merged, PR #36 |
| 45b real engine adapters | - | waits for the user (license check, see below) |
| 46 model setup logic | voice-setup | merged, PR #40 (command not registered yet; real model list later) |
| 47 push-to-talk session | voice-session | PAUSED, uncommitted (see below) |
| 49 wake-word session | - | after 47 |
| 48, 50 chat wiring | - | wait for the chat extras in `cli` |
| 51 live checks | - | needs the user's yes |

## Paused 2026-12-23 (user's order: off the critical path)
- Item 47's worker was stopped at its mutation step. Its code and tests are uncommitted in worktree
  `.claude/worktrees/agent-a9c67210ff7f74633` on local branch `voice-session` (from f542a59, not
  pushed): `src/agentos/voice/session.py`, `tests/voice/test_session.py`, maybe small additions to
  `tests/support/voice.py` and a local mutmut edit to `pyproject.toml` (only the `source_paths`
  entry may be committed; the narrowed test selection must not). On resume: review that state,
  start a worker there to finish mutation, commit, push and open the PR into `voice`.
- Next after 47: item 49 (wake-word session, same file). Then 45b once the user answers the
  license questions; 48 and 50 after the chat extras land in `cli`; 51 only with the user's yes.

## PM decisions (to copy into DECISIONS.md after the integration)
- Item 45 is split: 45a (protocols, plain error lines, fakes, fixtures, architecture test) now;
  45b (the real microphone, Whisper and Vosk adapters) after the packages pass the license check.
- `agentos.voice` stays free of HTTP: `voice/setup.py` gets the downloader and the audit log
  injected; the real downloader lives in `agentos.cli.voicesetup`. The setup logic takes the model
  list as an argument; the real pinned list (with SHA-256) is added once the hashes are known.
- Vosk is pinned to 0.3.44: 0.3.45 has no macOS wheel.
- Core events gained `Arm` and `CooldownOver`; the microphone stays open (detector) in wake-armed and
  cooldown, and the indicator says "wake word on" there.
- `tests/models/test_hosts.py` has an import-order ruff error inherited from `cli`; not voice's file.
- `/status` "voice: off" (VOICE 1) is wired with item 48 (it touches `cli/status.py`).

## Waiting on the user
- License check fails for the approved packages: numpy (needed by the Whisper binding) includes
  0BSD code, not on the allowlist; pywhispercpp 1.5.1 (MIT), tqdm 4.70.2 (MPL-2.0 AND MIT) and
  charset-normalizer 3.5.3 (MIT) only have the old `License:` field and need reviewed overrides.
- The real SHA-256 pins for the Whisper and Vosk models need one look-up from the approved hosts.
