# State

Where each step branch is, so a new session can resume. The PM updates this after every merged item
and every wave. One line per item; the TODO list (`docs/TODO.md`) stays the list of record.

## Steps in flight

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `cli` | pm (resumed 2026-12-23) | 1 | none | none; live checks 36 then 32 running (PM) | 36 then 32 (live, approved) after fixes 37-39 are merged | 23, 24, 26 and finding 5 (guard hook) need the user |

Merged in wave 1: 29 (PR #4), 33 (PR #3), 31 (PRs #5, #6), 34 (PR #7), 30 (PR #8), 35 (PR #12), 41 (guard), 38 and 40 (PR #16), 37 (PR #26), 39 (PR #29).
Steps 3, 4, 5, 7, 8, 9 and 10 are planned and approved (items 44-99, build order at the top of their TODO block); no step branch for them exists yet. Steps 2 and 6 (connectors and MCP) are replanned together as items 100-120 in a draft pull request (`plan-connectors-mcp`), waiting for the user's answers to Q1-Q10.
The live checks' test file waits, uncommitted, in the `pm-live` worktree (`tests/cli/test_coding_live.py`).

## Resume checklist

1. `git status`, then `git log --oneline -5` on the step branch.
2. `gh pr list --base <step branch>` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Read the table above, then `docs/TODO.md` for the next unticked items.
