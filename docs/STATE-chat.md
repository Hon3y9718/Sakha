# State of the `chat` step

The second PM's own state file, so the two PMs never edit the same one. `docs/STATE.md`
belongs to the `cli` PM. The TODO list (`docs/TODO.md`, items 20c-20h) stays the list of record;
the criteria are CHAT 1-34 in `docs/PLAN.md`.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `chat` (from `cli`, PRs into `chat`, then one PR into `cli`) | second PM | done | none | none | review of the PR `chat` into `cli` | nothing |

Waves: 1 = 20c-a, 20g-a, 20h-a; 2 = 20c-b, 20d-a, 20e-a; 3 = 20g-b, 20e-b, 20f-a;
4 = 20h-b, 20d-b, 20f-b; 5 = 20f-c, then the pull request `chat` into `cli`.

## Resume checklist

1. `git status`, then `git log --oneline -5` on `chat` (worktree `.claude/worktrees/chat`).
2. `gh pr list --base chat` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Before a wave: merge `origin/cli` into `chat`.

Plan approved 2026-12-23 with Q1-Q4 as recommended; `cli` merged in and PyYAML added before wave 1.
Merged in wave 1: 20g-a (PR #9), 20h-a (PR #10), 20c-a (PR #13). Wave 1 done.
`cli` (item 35) merged into `chat` 2026-12-23; the CHT 11 raw character escaped with the user's yes.
Resumed 2026-12-23 by a new PM: `cli` merged into `chat` again (guard fixes, review plan); suite 2409 passed. Wave 2 restarted: 20e-a and 20c-b finish in their old worktrees (`agent-a2832ab66c093c4ae`, `agent-af6fd632ef986ae01`); 20d-a restarted fresh on `chat-20d-fetch` (the stale worktree `agent-af8815d666095b4f4` is left untouched).
Merged in wave 2: 20e-a (PR #15).
Mutation rule changed by the user (CLAUDE.md testing rule 7, on `cli` 42b3079): per item only security-critical code is mutation tested (skills install, fetch, hashing, archive checks, unpacking, hosts, anything touching approvals or the sandbox); screens, slash commands, panels and glue wait for the final sweep. Merge `cli` before wave 3.
Merged in wave 2: 20c-b (PR #27); item 20c done. `cli` merged in again (suite 2545). Wave 3 order: 20e-b now (owns cli/app.py too, for `/skills use|reset`), 20g-b after it (shares cli/app.py), 20f-a after 20d-a merges.
Running now: 20d-a (`chat-20d-fetch`), 20e-b (`chat-20e-wiring`), 20f-b (`chat-20f-drafts`, moved up from wave 4: it touches only skills/drafts.py and tools/skilltool.py and does not register the tool).
Merged in wave 3: 20d-a (PR #28). 20f-a started. PM review worktree: `.claude/worktrees/chat-pm-review` (branch `chat-pm-review`, local only).
Merged in wave 3: 20f-b (PR #30).
Merged in wave 3: 20e-b (PR #31), 20f-a (PR #32); item 20e done. `cli` merged in again (suite 2751). Wave 4 runs one item at a time because all four share cli/app.py: 20g-b, then 20h-b, then 20d-b, then 20f-c.
Merged in wave 4: 20g-b (PR #33); item 20g done. 20h-b started.
Usage limit hit during wave 4 (20h-b had nothing saved; 20d-b had uncommitted work). Resumed after the reset: `cli` merged in again (suite 2762); both workers restarted in their worktrees (`agent-a3785d2cba9d0b585` for 20h-b, `agent-ad00381469f9a24ab` for 20d-b).
Merged in wave 4: 20d-b (PR #35); item 20d done (suite 2777).
Merged in wave 4: 20h-b (PR #46); items 20d, 20g, 20h done (suite 2812). Wave 5: 20f-c started.
Usage limit hit again during 20f-c; resumed 2026-12-24. The APP 5 timing flake was fixed in the app (PR #53). 20f-c resumed in `agent-a4e09643496ce9066`.
Merged in wave 5: 20f-c (PR #55); every item 20c-20h is done. `cli` merged in (suite 2831, ruff, pyright and licenses clean). The pull request from `chat` into `cli` is open (PR #56); left for the final sweep: mutation testing of the screen glue and `cli/drafted.py`, a test that `!` output is escaped on screen, and live checks (a skill script in the real sandbox, a real GitHub fetch and a real `git clone`), each needing the user's yes for network use.
