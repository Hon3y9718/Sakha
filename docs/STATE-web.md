# State: web (web interface)

Branch `web`, created 2026-12-24 from `origin/headless` with `origin/cli` merged in. PM notes so a new session can resume.
Plan: PLAN "Web interface (WEB)", WEB 1-24; items 121-128; design docs/design/web.md.
Merge `origin/headless` into `web` before each wave (the headless PM still works on metrics, events, routes, commands).

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 121 | base: render, host check, origin and form token, headers, static, frame, script test, mount | web-base | | starting |
| 122 | pairing, cookie session, sign out, revoke ends session, rate limit, audit | web-session | | after 121 |
| 123 | chat: send, follow live, cancel, transcript; owns the script | web-chat | | after 122 |
| 124 | approvals: two steps, one-time confirmation, `web` channel | web-approvals | | after 122 |
| 125 | devices, status, history | web-pages | | after 122 |
| 126 | manifest and icon | web-install | | after 123 |
| 127 | tests only: nothing received answers; full audit list | web-invariants | | after 123, 124 |
| 128 | live in Safari and Chrome | | | the user's yes only; never started by the PM alone |

Notes:
- The optional Safari test suite needs the user to run `safaridriver --enable` once; not set up without asking.
- Mutation tests per item on render, guard, session, approvals (no survivors in the confirmation and origin checks); chat and pages on their logic.
