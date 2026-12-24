# State: step 5, eval harness (`evals`)

Plan: "Eval harness (EVAL)" in `docs/PLAN.md`, approved 2026-12-23. Items use the merged TODO
numbers (old plan numbers in brackets). `main` (step 1) was merged into `evals` on 2026-12-24.
Decisions made so far are in `docs/DECISIONS.md` (2026-12-24 evals lines).

## Items

| Item | What | Branch | PR | Status |
|---|---|---|---|---|
| 46 (44) | case files and their checks (EVAL 1) | `evals-cases` | #39 | merged, 40 tests |
| 47 (45) | replay and recording (EVAL 4, 5, 11) | `evals-replay` | #42 | merged, 34 tests; mutation on the secret check: 21 killed, 11 equivalent |
| 48 (46) | results and the report (EVAL 12, 13) | `evals-report` | #37 | merged, 32 tests |
| 59 (47) | grading (EVAL 6-9) | `evals-grade` | #50 | merged, 30 tests; mutation: no survivors in safety/injection rules, 4 equivalent in the file check; full suite on the merge 3051 passed |
| 60 (48) | first case set (EVAL 14) | `evals-first-cases` | #47 | merged, 10 cases, 1 test; tune the cost cases' `max_tokens` (3000) after the first recording |
| 66 (49) | running a case and `agentos eval` (EVAL 2, 3, 10) | `evals-66-run` | #92 | merged: 66 tests (31 runner, 35 command) plus 3 for folder-independent recordings; mutation: no real survivors in run.py or the new replay masking (one uncovered: a recorded bad-arguments flag) |
| 95 (50) | first live recording | | | yes relayed 2026-12-24 (stop if projected spend passes $2.50); the live command was blocked by the auto-mode permission check, so nothing ran and nothing was spent. Command to run: `uv run agentos eval --live --model openai:gpt-4.1-mini --max-tokens 400000 --runs 1 --record --save` from the `evals` checkout root |

## Notes

- A load-flaky `tests/cli/test_app.py::test_app_5_...` failure was seen once under parallel load;
  it passes alone.
- Old item worktrees under `.claude/worktrees/agent-*` for `evals-*` hold only pushed work.

## Resume

1. `git log --oneline -5 origin/evals`; `gh pr list --base evals`; `git worktree list`.
2. Items 46-66 are merged; whole suite 3117 passed, ruff, pyright and licenses clean. The
   `evals` into `main` pull request is open for the user. Left: item 95 (live recording), only
   after the user's yes; until then an offline `agentos eval` reports every case `not recorded`.
