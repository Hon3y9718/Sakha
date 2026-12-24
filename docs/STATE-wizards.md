# State of the `wizards` step

The `wizards` PM's own state file. The TODO list (`docs/TODO.md`, items 129-136) stays the list
of record; the criteria are WIZ 1-17 in `docs/PLAN.md` section 14.

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `wizards` (from `main`, plan from `plan-wizards` merged in; PRs into `wizards`, then one PR into `main`) | wizards PM | 2 done | none | none | 132-135 wait on their steps, then 136 | the pull request `wizards` into `main` (129 and 130) |

Waves: 1 = 129; 2 = 130 (needs the engine). 131 is dropped (Google moves to Google's MCP
servers, PLAN GMCP, PR #88). 132 waits for connectors Part A, 133 for deployment (76), 134 for
`agentos serve` (70), 135 for voice and hands, 136 is last.

Coordination with other steps (not merged into `main` yet):
- `access` adds a command table (`cli/usage.py`) and a catalogue whose test fails when a command
  has no entry. Whichever of `access` and `wizards` reaches `main` second adds `doctor` and
  `setup` to that table (marked as wizards).
- `access` brings the folder-trust question, suggested folders and grants in `config.toml`. Until
  it is merged, `agentos setup` writes `[files] allowed` through `cli/home.py`; afterwards it
  offers the suggested folders and saves them as grants with the `access` writer.
- `headless` brings `[server] daily_spend_limit_usd`. Until it is merged, `agentos setup` has no
  spend-limit step; the step is added once the setting exists on `main`.

Merged: 129 (PR #101; 97 tests in its files; mutation on the engine 156 of 164 killed, the rest wording or equivalent); 130 (PR #102; 13 new tests; glue, left for the final mutation sweep). Whole suite on `wizards` 2026-12-24: 2965 passed, ruff, pyright and licenses clean.

## Resume checklist

1. `git status`, then `git log --oneline -5` on `wizards` (worktree `.claude/worktrees/wizards`).
2. `gh pr list --base wizards` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
