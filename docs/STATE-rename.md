# State: rename step (PLAN 28)

Updated 2027-01-01 by the rename PM.

## Done on branch `rename` (squash-merged item PRs)
- Migration module `src/agentos/cli/oldnames.py` with tests (41). Mutation run 53103092050 queued on `rename` for `agentos.cli.oldnames.x_*`; read survivors from its log, add tests to `tests/cli/test_oldnames.py`.
- `scripts/rename.py`, `scripts/rename_allow.py`, `scripts/pending/test_no_old_name.py`, `tests/scripts/test_rename.py`. Proven on a copy of main from 2026-12-31: 645 files, 4604 lines, 6 moves; ruff, pyright, whole suite (6027 passed) green.

## Not done
- Re-check on current main (after #224) was blocked: see the report.
- Wiring `oldnames.py` into startup (one question at a time, only on yes); needs the renamed tree.

## Steps to tag v0.0.1 (in order)
1. Merge #241 and #257 into main (owner). Then public_url and docs-site PRs if they are to be in v0.0.1.
2. Fetch origin/main; create a fresh worktree on a new branch from origin/main; merge origin/rename into it (tool files and `oldnames.py` only). `src/agentos/cli/oldnames.py` must still be under `src/agentos`.
3. `uv run python scripts/rename.py --dry-run`, then the real run. The tool rewrites every tracked text file, so `docs-site/` and `docs/deploy/` are covered automatically. Lock files (uv.lock, package-lock.json) are skipped: regenerate with `uv lock`, and `npm install --package-lock-only` in any folder whose package name changed.
4. Hand edits: "an agentos" becomes "a Sakha" (five places last time, re-scan); `uv lock`; `uv sync`.
5. Add one DECISIONS line "renamed on DATE" (DATE not later than `HISTORIC_THROUGH` in `scripts/rename_allow.py`, or raise it); update PLAN, TODO, STATE.
6. Commits: one for CLAUDE.md, `.claude/` (hooks, settings, agents) on its own; one for everything else. List the first in the PR body.
7. Whole suite once (one test process at a time), ruff, pyright, `scripts/check_licenses.py`, the scan test (moved to `tests/` by the tool), reviewer agent. Open ONE PR into main for the owner.
8. Owner merges. Then re-record the evals whose prompt text changed, live on `openai:gpt-4.1-mini` (about 2 cents), only on the owner's yes; `sakha eval` must pass offline.
9. Wire the old-name move into startup, owner's fresh-machine and upgrade check, tag `v0.0.1` (owner).
