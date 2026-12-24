# State of the `access` step

The `access` PM's own state file. The TODO list (`docs/TODO.md`, items 137-141) stays the list
of record; the criteria are ACC 1-13 in `docs/PLAN.md` section 15.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `access` (from `main`, plan from `plan-access` merged in; PRs into `access`, then one PR into `main`) | access PM | 2 | none | 138 (`access-138-trust`) | 139, then 141 | PR #83 (plan) into `main` |

Waves: 1 = 137 and 140 (no shared file); 2 = 138 (after 137); 3 = 139 (after 138, shares the
chat and commands files); 4 = 141 (after 138 and 140), then the pull request `access` into `main`.

## Resume checklist

1. `git status`, then `git log --oneline -5` on `access` (worktree `.claude/worktrees/access`).
2. `gh pr list --base access` for open item pull requests.
3. `git worktree list` for item worktrees still in use.

Merged in wave 1: 140 (PR #90, suite 2927 passed, ruff, pyright and licenses clean).
Merged in wave 1: 137 (PR #104, suite 3055 passed, ruff, pyright and licenses clean). Wave 2: 138 started.
