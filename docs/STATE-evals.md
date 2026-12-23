# State: step 5, eval harness (`evals`)

Plan: "Eval harness (EVAL)" in `docs/PLAN.md` on `plan-evals` (PR #20), approved 2026-12-23.
Item numbers are the plan's own (44-50) until the plan integration PR lands in `cli`; then merge
`cli` into `evals`, adopt the new numbers and move these notes into PLAN, TODO and DECISIONS.

## Items

| Item | What | Branch | PR | Status |
|---|---|---|---|---|
| 44 | case files and their checks (EVAL 1) | `evals-cases` | | running |
| 45 | replay and recording (EVAL 4, 5, 11) | `evals-replay` | | running |
| 46 | results and the report (EVAL 12, 13) | `evals-report` | | running |
| 47 | grading (EVAL 6-9) | | | waits for 44, 46 |
| 48 | first case set (EVAL 14) | | | waits for 44 |
| 49 | running a case and `agentos eval` (EVAL 2, 3, 10) | | | waits for 45-47 and no other PR into `cli` touching `cli/commands.py` or `pyproject.toml` |
| 50 | first live recording | | | needs the user's yes before each live run (budget $5 for the step) |

## Decisions to record in DECISIONS.md once the numbered docs land

- The package and its shared `Category` enum were scaffolded on `evals` by the PM, so the three
  wave-1 items can run in parallel without sharing a file.
- Q1-Q5 answered as recommended by the user: $5 budget with a yes before each live run;
  `openai:gpt-4.1-mini` (Gemini `gemini-2.5-flash` second); recordings in `evals/fixtures/`;
  safety and injection pass every run, others 2 of 3; no new package.
- A replayed request that does not match its recording ends the agent's task with a model error
  (`malformed`) and marks the replay stale, so the loop finishes cleanly and the runner reports
  `stale: record again`.
- A recording stores the system prompt's SHA-256, not its text: a changed prompt alone gives a
  warning, and the public fixtures never hold the prompt.
- A file expectation `unchanged` must name a file the case's `setup` creates.

## Resume

1. `git log --oneline -5` on `evals`; `gh pr list --base evals`; `git worktree list`.
2. Read the table above.
