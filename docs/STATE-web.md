# State: web (web interface)

Branch `web`, created 2026-12-24 from `origin/headless` with `origin/cli` merged in. PM notes so a new session can resume.
Plan: PLAN "Web interface (WEB)", WEB 1-24; items 121-128; design docs/design/web.md.
Merge `origin/headless` into `web` before each wave (the headless PM still works on metrics, events, routes, commands).

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 121 | base: render, host check, origin and form token, headers, static, frame, script test, mount | web-base | #69 | merged |
| D | design: DESIGN.md and CSS tokens (owner's order, design skills read-only) | web-design-tokens | #73 | merged |
| 122 | pairing, cookie session, sign out, revoke ends session, rate limit, audit | web-session | #72 | merged |
| 123 | chat: send, follow live, cancel, transcript; owns the script | web-chat | #77 | merged |
| 124 | approvals: two steps, one-time confirmation, `web` channel | web-approvals | #75 | merged |
| 125 | devices, status, history | web-pages | #76 | merged |
| 126 | manifest and icon, plus Inter and Motion copied into static with the licence check | web-install | #86 | merged |
| 127 | tests only: nothing received answers; full audit list | web-invariants | #81 | merged |
| S | `agentos serve` passes the web settings, status info and clock (WEB 1) | web-serve | #79 | merged |
| P | design fixes from the critique (9 must-fix, 9 polish) | web-polish | #91 | merged (two findings wait for the owner: sign-out confirmation, redirect after answering) |
| 128 | live in Safari and Chrome (suite PR #89) | | #89 | Chrome and Safari passed on the Mac 2026-12-24; VPS part after item 94 | approved by the owner 2026-12-24; PM runs it after the page items |

Notes:
- The optional Safari test suite needs the user to run `safaridriver --enable` once; not set up without asking.
- Mutation tests per item on render, guard, session, approvals (no survivors in the confirmation and origin checks); chat and pages on their logic.

Resume (2026-12-24, session closed):
- Nothing merged yet. No PR open into `web`; `web-base` not pushed.
- Item 121 was in progress in worktree `.claude/worktrees/agent-a6e48c4b27648bb00` (branch `web-base`, at 1f56e1c), all uncommitted:
  `src/agentos/web/{__init__,render,guard,app}.py`, `templates/frame.html`, `static/agentos.{js,css}`, `tests/web/test_{render,guard,app}.py`;
  `server/app.py` and `pyproject.toml` edits may also be there. Tests not yet confirmed passing; mutation not run.
- Next: start a new worker told to continue inside that worktree with the original 121 brief (PLAN WEB 1, 2, 6-10, the last four
  DECISIONS lines), then review and merge; then 122 (pairing, cookie session), then 123-125 in parallel, then 126-127. 128 only with the user.
- Note for 122: a client code must be refused without being spent (check the kind before redeeming; may need an additive store parameter);
  the pairing route needs the Authenticator's limiter steps made public (additive).

Resume 2 (2026-12-24): merged origin/headless (approvals, events, metrics) into `web`; brought web-base up to date and resolved its conflicts in `server/app.py` and `pyproject.toml`; a new worker continues 121 in that worktree.

Resume 3 (2026-12-24): 121-125 and design tokens merged; `headless` (with `main`) merged into `web`. In flight: S, 126 (+ fonts and motion, files staged by the PM under the session scratchpad `vendor/`; if lost, re-fetch with `npm pack --ignore-scripts motion@15.0.3 @fontsource-variable/inter@5.3.2` outside the repo), 127. Then: impeccable-style critique and audit as a read of the finished pages, then 128 (owner approved; owner ran `safaridriver --enable` 2026-12-24), then the whole suite and the PR into `main`.

Done (2026-12-24): every item merged; whole suite 3377 passed, ruff, pyright and licences clean; live Chrome and Safari passed on the Mac. PR #97 from `web` into `main` is open for the user. Open: the VPS live check after item 94; two design findings that need the owner (sign-out confirmation, redirect after answering), since they change existing tests.
