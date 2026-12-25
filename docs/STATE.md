# State

Where each step branch is, so a new session can resume. The PM updates this after every merged item
and every wave. One line per item; the TODO list (`docs/TODO.md`) stays the list of record.

## Steps in flight

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `config` | config PM | done for now | none | none | 150 (after 112), 153 (after the web redesign) | the PR from `config` into `main`; see `docs/STATE-config.md` |
| `cli` | pm | done | PR #2 ready for the user (2026-12-24) | none | the user reviews and merges PR #2 into main | PR #2; the CLAUDE.md lines for item 26 |
| `orders` | pm | done | none | none | the owner reviews PR #128 into `main` | PR #128 (details in `docs/STATE-orders.md`) |
| `ci-main` | pm | done | PR #108 for the user (2026-12-24): items 42 and 155 | none | a green Ubuntu run, then the user merges #108, creates the `release` environment and pushes `v0.0.0.1` | PR #108; the `release` environment; branch protection; item 43 still unapproved |
| `evals-95-recordings` | pm | done | the first recordings and saved result, PR for the user (2026-12-24) | none | the user merges it into main | that PR; the CLAUDE.md Layout and Commands lines for evals |
| `headless` | pm | done in code | none | none | the owner reviews the `headless` pull request into `main`; then 58, 76, 94 on the owner's VPS | that PR; the VPS (details in `docs/STATE-headless.md`) |

Merged in wave 1: 29 (PR #4), 33 (PR #3), 31 (PRs #5, #6), 34 (PR #7), 30 (PR #8), 35 (PR #12), 41 (guard), 38 and 40 (PR #16), 37 (PR #26), 39 (PR #29), 23b (PR #52), live 36 and 32 passed, 40b (PR #62); chat extras via #56. Full pass 2026-12-24: 2914 tests green.
Steps 3, 4, 5, 7, 8, 9 and 10 are planned and approved (items 44-99, build order at the top of their TODO block); no step branch for them exists yet. Steps 2 and 6 (connectors and MCP) are being replanned together.
The live checks are `tests/cli/test_coding_live.py` on `cli` (run with `-m live`).

## Resume checklist

1. `git status`, then `git log --oneline -5` on the step branch.
2. `gh pr list --base <step branch>` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Read the table above, then `docs/TODO.md` for the next unticked items.
