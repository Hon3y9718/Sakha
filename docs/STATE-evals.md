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
| 66 (49) | running a case and `agentos eval` (EVAL 2, 3, 10) | `evals-66-run` | #92 | in review: 63 tests; PM asked for recordings to be independent of the throwaway folder path (tool output and call arguments hold it) |
| 95 (50) | first live recording | | | needs the user's yes before each live run (budget $5 for the step, `openai:gpt-4.1-mini`); do not start without it |

## Notes

- A load-flaky `tests/cli/test_app.py::test_app_5_...` failure was seen once under parallel load;
  it passes alone.
- Old item worktrees under `.claude/worktrees/agent-*` for `evals-*` hold only pushed work.

## Resume

1. `git log --oneline -5 origin/evals`; `gh pr list --base evals`; `git worktree list`.
2. Read the table above. When 66 is merged and the whole suite, ruff, pyright and licenses pass,
   open the `evals` into `main` pull request for the user (item 95 can follow in a later PR).
