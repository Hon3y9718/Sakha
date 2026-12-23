# State of the `chat` step

The second PM's own state file, so the two PMs never edit the same one. `docs/STATE.md`
belongs to the `cli` PM. The TODO list (`docs/TODO.md`, items 20c-20h) stays the list of record;
the criteria are CHAT 1-34 in `docs/PLAN.md`.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `chat` (from `cli`, PRs into `chat`, then one PR into `cli`) | second PM | 1 | none | 20c-a | wave 2: 20c-b, 20d-a, 20e-a (20c-b waits for PM1's item 35, which edits `cli/app.py`) | nothing |

Waves: 1 = 20c-a, 20g-a, 20h-a; 2 = 20c-b, 20d-a, 20e-a; 3 = 20g-b, 20e-b, 20f-a;
4 = 20h-b, 20d-b, 20f-b; 5 = 20f-c, then the pull request `chat` into `cli`.

## Resume checklist

1. `git status`, then `git log --oneline -5` on `chat` (worktree `.claude/worktrees/chat`).
2. `gh pr list --base chat` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Before a wave: merge `origin/cli` into `chat`.

Plan approved 2026-12-23 with Q1-Q4 as recommended; `cli` merged in and PyYAML added before wave 1.
Merged in wave 1: 20g-a (PR #9), 20h-a (PR #10).
