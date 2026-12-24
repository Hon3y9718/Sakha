# State: voice (step 9)

PM notes for the `voice` branch until the plan integration lands in `cli`. Item numbers are the
plan's own (44-51, `origin/plan-voice`); they change after the integration.

## Items (numbers as merged into PLAN; old plan numbers in brackets)

| Item | Branch | Status |
|---|---|---|
| 74 [44] core logic and config | voice-core | merged, PR #41 |
| 53a [45a] protocols, error lines, test fakes and fixtures | voice-audio | merged, PR #36 |
| 53b [45b] real engine adapters, packages, licence allowlist and overrides | voice-53b-engines | merged, PR #85 (15 engine tests; adapters go to the final mutation sweep) |
| 89 [46] model setup logic | voice-setup | merged, PR #40; real list, redirect, unpack and the command merged as 89b, PR #99 |
| 78 [47] push-to-talk session | voice-session | merged, PR #84 (29 session tests; mutation 120 of 126 caught, 6 equivalent or cosmetic) |
| 83 [49] wake-word session | voice-83-wake | merged, PR #87 (11 wake tests, two equivalent survivors) |
| 90, 91 [48, 50] chat wiring | - | 90 waits for item 88 (step 7, shares cli/app.py and /status); 91 after 90. Import engines.py only when voice is on |
| 97 [51] live checks | - | needs the owner's yes |

## 2026-12-24
- `origin/main` (step 1) merged into `voice`; suite 2993 passed, ruff, pyright and licences clean.
- 0BSD added to CLAUDE.md rule 13 on `voice` by the owner's approval (mention it in the step PR).
- Model hashes looked up (see DECISIONS). Waiting on the owner: the huggingface.co redirect to
  us.aws.cdn.hf.co (a new host) and unpacking the Vosk zip in setup.

## Paused again 2026-12-24 after item 83
Nothing is running. Next: answer the owner's two setup points, then the real model list and the
`agentos voice setup` command; 90 once item 88 is merged; 91; 97 with the owner.

## 2026-12-24, later
Owner approved the redirect host and the zip unpacking. Item 89b (real model list, redirect,
unpack, `agentos voice setup` registered) started on branch `voice-89b-models`.

Item 89b merged (PR #99). Nothing is running. Left: 90 (after item 88 in step 7), 91, 97 with the owner.
