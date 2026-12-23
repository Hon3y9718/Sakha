# State: step 8, hands

Branch `hands`, from `origin/cli`. Plan: the "Hands (HANDS)" section on `plan-hands` (PR #17), plan item numbers 44-50
until the plan integration lands in `cli`; then merge `cli` into `hands`, adopt the new numbers and update PLAN, TODO and
DECISIONS (until then this file holds the notes).

| Item (plan no.) | What | Branch | PR | Status |
|---|---|---|---|---|
| 44 | core contract, app and risk rules, outline (HANDS 3-9) | `hands-core` | | running |
| 45 | MCP stdio client for the driver (HANDS 13) | `hands-mcpclient` | | running |
| 0 (spike) | install pinned driver, record fixtures | | | waiting for the user's yes (new download host) |
| 46, 47 | adapter; seven tools and architecture test | | | after 44, 45 and the spike fixtures |
| 48 | config and chat wiring | | | after 46, 47, one after another with other steps touching config and runtime |
| 49, 50 | live checks | | | only after the user's yes |

## Decisions (to move into DECISIONS.md after the integration)
- Core rules take plain values (bundle ids, element references, the latest window state) and return the existing
  `Safe | Risky | Refused`, so the gate and tools reuse what step 1 built.
- The outline is not wrapped in untrusted tags by core: the agent loop already wraps every tool output.

## Resume
1. `git log --oneline -5 hands`, `gh pr list --base hands`, `git worktree list`.
2. Read the table above.
