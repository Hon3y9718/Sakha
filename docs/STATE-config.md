# State of the `config` step

The `config` PM's own state file. The TODO list (`docs/TODO.md`, items 148-154) stays the list of
record; the criteria are CFGX 1-8 and DBG 1-10 in `docs/PLAN.md` sections 16 and 17.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `config` (from `main`; PRs into `config`, then one PR into `main`) | config PM | done for now | none | none | 150 after item 112; 153 after the web redesign | the PR from `config` into `main` |

Waves: 1 = 154 (gate, agent loop) and 148 (config commands; no shared file); 2 = 151 (debug
timeline in core, after 154); 3 = 152 (`agentos debug export`, after 151). Waiting: 149 (needs the
`access` grants writer in `main` or in `config`), 150 (needs item 112), 153 (needs the web
redesign merged).

## Resume checklist

1. `git status`, then `git log --oneline -5` on `config` (worktree `.claude/worktrees/config`).
2. `gh pr list --base config` for open item pull requests.
3. `git worktree list` for item worktrees still in use.

2026-12-24: PAUSED on the coordinator's order (the owner's Mac was overloaded). Item 154 (`config-154-gate-rules`) and item 148 (`config-148-config-commands`) were told to stop, commit work in progress and push; no PR merged yet. 154 had the PM's OK for the exact-fields update in two `tests/core/test_agent.py` tests (see DECISIONS). On resume: check both branches, resume the two workers, review their PRs, then 151 and 152.
154 paused at 5a8e4ce (pushed): code, the two approved test updates and the new gate-rule tests are in, 60 tests pass, ruff and pyright clean; left: mutation on the gate and agent changes, then the PR.
148 paused, work in progress pushed: show, path and validate with sources, line numbers on errors, runtime sections refused, 325 tests pass; left: pyright, mutation on the secret-hiding and secret-refusing functions, then the PR.

2026-12-25: merged 154 (#119), 151 (#124), 148 (#122), 152 (#129); `main` (folder access, orders, CI) merged into `config` at 8e28a22, suite 4255 passed plus the one usage fix. 149 running (shared safe writer, `config set`). Still waiting: 150 (needs item 112), 153 (needs the web redesign).
2026-12-25: 149 merged (#138). `main` merged in again (remote server, runbook, EC2 docs). Whole suite 4435 passed; ruff, pyright and licenses clean. PR from `config` into `main` opened for the owner.
