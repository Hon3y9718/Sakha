# State of the `config` step

The `config` PM's own state file. The TODO list (`docs/TODO.md`, items 148-154) stays the list of
record; the criteria are CFGX 1-8 and DBG 1-10 in `docs/PLAN.md` sections 16 and 17.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `config` (from `main`; PRs into `config`, then one PR into `main`) | config PM | 1 | none | 154, 148 | 151, then 152 | none |

Waves: 1 = 154 (gate, agent loop) and 148 (config commands; no shared file); 2 = 151 (debug
timeline in core, after 154); 3 = 152 (`agentos debug export`, after 151). Waiting: 149 (needs the
`access` grants writer in `main` or in `config`), 150 (needs item 112), 153 (needs the web
redesign merged).

## Resume checklist

1. `git status`, then `git log --oneline -5` on `config` (worktree `.claude/worktrees/config`).
2. `gh pr list --base config` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
