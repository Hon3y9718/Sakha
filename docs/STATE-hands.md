# State: step 8, hands

PAUSED 2026-12-23 by the user's order (usage budget and machine load). Do not start, review or merge until told to resume.
On resume: start a worker in the existing mcpclient worktree to finish the mutation run, commit, push and open the PR into `hands`; then review and merge. After that the step waits for the user's yes on the driver spike (new download host).

Branch `hands`, from `origin/cli`. Plan: the "Hands (HANDS)" section on `plan-hands` (PR #17), plan item numbers 44-50
until the plan integration lands in `cli`; then merge `cli` into `hands`, adopt the new numbers and update PLAN, TODO and
DECISIONS (until then this file holds the notes).

| Item (plan no.) | What | Branch | PR | Status |
|---|---|---|---|---|
| 44 | core contract, app and risk rules, outline (HANDS 3-9) | `hands-core` | #45 | merged (46 tests, suite 2185) |
| 45 | MCP stdio client for the driver (HANDS 13) | `hands-mcpclient` | none | PAUSED: worker stopped mid mutation run; code and tests uncommitted in worktree `.claude/worktrees/agent-ad13568a49e721381` (mcpclient.py, test_mcpclient.py, tests/fixtures/mcp/), branch at a74a47c, nothing pushed |
| 0 (spike) | install pinned driver, record fixtures | | | waiting for the user's yes (new download host) |
| 46, 47 | adapter; seven tools and architecture test | | | after 44, 45 and the spike fixtures |
| 48 | config and chat wiring | | | after 46, 47, one after another with other steps touching config and runtime |
| 49, 50 | live checks | | | only after the user's yes |

## Decisions (to move into DECISIONS.md after the integration)
- Core rules take plain values (bundle ids, element references, the latest window state) and return the existing
  `Safe | Risky | Refused`, so the gate and tools reuse what step 1 built.
- Hands protocol methods take the action dataclass; acts return None. `check_still_front` refuses only on a different
  front app or one no longer allowed, not on a changed window title. Only clicks check the flag words (label, role and
  window title). In a task not started by a user command every hands action, reads included, is Risky and flagged.
  The never-allowed list is compared case-insensitively and includes the common third-party terminals and password
  managers beyond the plan's named examples (stricter).
- Outline: header `Window "title" of bundle` (title cut to 200 chars), lines `<indent>role "label" [value="..."] [ref]`,
  `[N more elements cut]`; the 16 KB cap includes header and cut line.
- Pre-existing on `cli`: ruff import-order error in tests/models/test_hosts.py (not ours; must be fixed on cli before the
  step PR, since it is an existing test file).
- The outline is not wrapped in untrusted tags by core: the agent loop already wraps every tool output.

## Resume
1. `git log --oneline -5 hands`, `gh pr list --base hands`, `git worktree list`.
2. Read the table above.
