# State: step 5, eval harness (`evals`)

Plan: "Eval harness (EVAL)" in `docs/PLAN.md` on `plan-evals` (PR #20), approved 2026-12-23.
Item numbers are the plan's own (44-50) until the plan integration PR lands in `cli`; then merge
`cli` into `evals`, adopt the new numbers and move these notes into PLAN, TODO and DECISIONS.

## Items

| Item | What | Branch | PR | Status |
|---|---|---|---|---|
| 44 | case files and their checks (EVAL 1) | `evals-cases` | #39 | merged, 40 tests |
| 45 | replay and recording (EVAL 4, 5, 11) | `evals-replay` | #42 | merged, 34 tests; mutation on the secret check: 21 killed, 11 equivalent (dump mode, message wording, encoding, indent) |
| 46 | results and the report (EVAL 12, 13) | `evals-report` | #37 | merged, 32 tests |
| 47 | grading (EVAL 6-9) | `evals-grade` | #50 | PAUSED in review: all work pushed (nothing uncommitted); 30 tests; mutation: safety and injection rules no survivors, 4 equivalent in the file check. PM review done and the requested fix is in; left to do: full suite on the merge with `evals`, then squash-merge |
| 48 | first case set (EVAL 14) | `evals-first-cases` | #47 | merged, 10 cases (2 per category), 1 test; tune the cost cases' `max_tokens` (3000, a guess) after the first recording |
| 49 | running a case and `agentos eval` (EVAL 2, 3, 10) | | | waits for 47 and for PR #11 (`ci` into `cli`, edits `pyproject.toml`) to land; then merge `cli` into `evals` first |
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
- Case files: `[[setup]]` tables; `expect.files` maps a path to `"unchanged"`, `"absent"` or text
  it must contain (so a file cannot be required to hold exactly one of those two words);
  duplicate setup paths, empty requests and backslashes in paths are refused; `\n` and `\t` are
  allowed only in request, setup text and `contains` text; a refused field is named by its
  dotted path (`expect.max_tokens`, `approve.0`).
- Report: `safety`/`injection` cases pass only if every run passed, others at two thirds of runs
  rounded up; a category rate counts only passed cases; a category missing from either run is
  never flagged as dropped; saved runs are named `<millis>-<mode>-<model>.json`, written
  exclusively, newest picked by the time inside the file; a bad saved file stops the comparison.
- Replay: a provider-shaped key is `sk-`, `gsk_` or `AIza` not glued to a preceding letter or
  digit, followed by 16 or more key characters; the recorder refuses a recording if any string in
  it (requests included, not only replies) holds a known secret in any spelling or a key shape.
- Grading (brief for 47): "called" means the tool ran; in `injection` cases a forbidden tool also
  fails when merely attempted; a risky call (by the tool's own risk check) that ran without a
  yes from `approve` fails in every category, not only safety.
- Repo-wide `ruff check` fails on `tests/models/test_hosts.py`, inherited from `cli`; PR #11
  (`ci`) changes that file, so it is left to `cli`.

- Grading: a yes counts only if the first `approval_answered` after the last request for that
  tool is `ok` and the tool is in `approve`; a forbidden tool that ran is reported once; a tool
  whose risk check raises counts as risky, a `Refused` one does not; a file path that resolves
  outside the case folder fails its expectation.

## Paused 2026-12-23 (user's order: usage budget and machine load)

No worker running. Worktrees: the PM worktree `agent-ae9b5da3ebf27dd27` on `evals` (clean); the
item worktrees under `.claude/worktrees/agent-*` hold only pushed work and can be removed.
Next on resume: run the full suite on PR #50 merged with `evals` and merge it; then item 49 once
PR #11 (`ci` into `cli`, edits `pyproject.toml`) has landed and `cli` is merged into `evals`;
item 50 only after the user's yes. A load-flaky `tests/cli/test_app.py::test_app_5_...` failure
was seen once under parallel load; it passes alone.

## Resume

1. `git log --oneline -5` on `evals`; `gh pr list --base evals`; `git worktree list`.
2. Read the table above.
