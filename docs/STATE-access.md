# State of the `access` step

The `access` PM's own state file. The TODO list (`docs/TODO.md`, items 137-141) stays the list
of record; the criteria are ACC 1-13 in `docs/PLAN.md` section 15.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `access` (from `main`, plan from `plan-access` merged in; PRs into `access`, then one PR into `main`) | access PM | done | none | none | the owner reviews PR #123 (`access` into `main`) | PR #83 (plan) into `main` |

Waves: 1 = 137 and 140 (no shared file); 2 = 138 (after 137); 3 = 139 (after 138, shares the
chat and commands files); 4 = 141 (after 138 and 140), then the pull request `access` into `main`.

## Resume checklist

1. `git status`, then `git log --oneline -5` on `access` (worktree `.claude/worktrees/access`).
2. `gh pr list --base access` for open item pull requests.
3. `git worktree list` for item worktrees still in use.

Merged in wave 1: 140 (PR #90, suite 2927 passed, ruff, pyright and licenses clean).
Merged in wave 1: 137 (PR #104, suite 3055 passed, ruff, pyright and licenses clean). Wave 2: 138 started.
2026-12-24: 138 is in progress in `.claude/worktrees/agent-a8f4072b37c7c7cbf` (branch `access-138-trust`, one local commit, not pushed, mutation runs in progress). It must keep the STA 6 test unchanged (file tools registered on the first grant). Then 139 (`agentos folders`, `/folders`, suggested places, catalogue entries), then 141, then the PR `access` into `main`. 141 note: there is no eval harness on this branch, so the ACC 13 case needs either recorded-reply tests or waiting for step 5.
Merged in wave 2: 138 (PR #107, suite 3097 passed, ruff, pyright and licenses clean). Wave 3: 139 started.
139 merged (PR #112). Main merged into `access` (suite 3847 passed after one exact-count update). 141 running (`access-141-evals`); the PM records its eval cases live on OpenAI gpt-4.1-mini afterwards, then opens the PR `access` into `main`.
141 merged (PR #117) and its cases recorded live; every item of the step is merged.
