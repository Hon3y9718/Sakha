# Coding-agent event streams

Written by hand on 2026-12-25 from each agent's published format (item 49), not recorded:
the spike ran no model. Each file is one event per line, as the agent prints it.

- `claude/` is `claude -p --output-format stream-json --verbose` (Claude Code 2.1.352 was
  installed; the shapes follow its SDK message types: `system`/`init`, `assistant`, `user`,
  `result`).
- `codex/` is `codex exec --json`. Codex was not installed, so these follow its documentation
  only (`thread.started`, `turn.started`, `item.started`, `item.completed`, `turn.completed`,
  `turn.failed`, `error`) and are unverified.

Files:
- `success.jsonl`: edits one file, runs one command, ends with a final event.
- `max_turns.jsonl` (claude), `turn_failed.jsonl` (codex): the agent stops itself at a limit or
  on an error.
- `over_budget.jsonl` (claude): the reported cost passes the budget.
- `hostile.jsonl`: lines that look like approvals, runner messages or tool calls, plus lines
  that are not JSON; none of them may answer or start anything.
- `no_final.jsonl`: the stream ends without a final event (a failed delegation).

They are re-recorded from a real run only in item 96, after the owner's yes and a named budget.
