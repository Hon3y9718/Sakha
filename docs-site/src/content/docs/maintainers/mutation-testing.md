---
title: "Mutation testing"
description: "How to check that tests can really fail, by running mutmut locally or on GitHub, and what to do with survivors."
---

A passing test suite only tells you the tests did not complain. Mutation testing asks a harder question: if the code were wrong, would a test notice? The tool (`mutmut`) makes small deliberate breaks in the code, such as flipping a comparison or deleting a line, one at a time, and runs the tests each time. A break the tests catch is "killed". A break nobody notices is a "survivor", and it points at a gap in the tests. Sakha uses it on the code where a gap is dangerous.

## When it is required

CLAUDE.md requires a mutation run per item on security-critical code:

- the permission gate and the agent loop
- the audit log
- secrets and redaction
- model adapters
- the file and shell tools, and the shell risk reader
- the guard hook

Only the functions you wrote or changed, one run at a time. Screens, slash commands and glue code are skipped per item and covered by one final sweep at the end of the project (run one module at a time with nothing else running). The PM may also order a run anywhere it judges the tests need it.

## Running it on your machine

```text
uv run mutmut run --max-children 2 "agentos.core.gate.x*"
```

- A name pattern picks the functions. Module-level functions are named `x_name`, and underscore functions `x__name`. Methods are `xǁClassǁmethod`. The separator is the character `ǁ` (U+01C1).
- Whole-package runs crash, so always name functions.
- Use `--max-children 2` on a small machine. Only one run at a time, because each run copies the project and runs the suite many times.
- Results: `uv run mutmut results`, and `uv run mutmut show <mutant name>` prints the change.
- Delete the generated `mutants/` folder afterwards. It contains deliberately broken code.

The settings are in `pyproject.toml` under `[tool.mutmut]`: which source files are mutated (`source_paths`), which extra files are copied so tests can import them (`also_copy`), and which test files are skipped. The database tests need the `forkserver` isolation that is set there.

## Running it on GitHub

`.github/workflows/mutation.yml` runs the same tool on GitHub's machines, one runner per target, so a long run does not hold up your computer.

```text
gh workflow run mutation.yml -f targets='["agentos.core.gate.x*"]'
```

| Input | Meaning |
|---|---|
| `targets` | Required. A JSON list of 1 to 50 name patterns. |
| `ref` | Branch or commit to test. Default: the ref the run started on. |
| `max_children` | Parallel test processes per runner, 1 to 8 (default 4). |
| `os` | `ubuntu-latest` (default) or `macos-latest`. Code that only works on a Mac can only be killed on a Mac. |

How it is kept safe: it starts by hand only, never on a pull request or a push. It has a read-only token and no secrets, its actions are pinned to exact commits, and inputs reach shell steps only through environment variables. `scripts/mutation_targets.py` checks every input first.

**The limit of three.** Agents may start this workflow, but the guard hook (`.claude/hooks/guard.py`) allows only this workflow with only those four inputs, and refuses to start a fourth while three runs are already queued or running (or if it cannot count them). The workflow file must already be on `main` before it can be started.

Each target writes its killed, survived and timeout counts to the job summary, plus the diff of every survivor, and a final job lists totals. Artifacts are kept 14 days.

## What to do with survivors

1. Read each survivor with `mutmut show`. Ask: would this change the behaviour a user or an invariant depends on?
2. If yes, it is a real gap. Write a test for it, added to the existing test file for that module (never a file named `*_more.py`), and run again.
3. Accept a survivor that is **equivalent** (the change makes no observable difference), **cosmetic** (only message wording), a colour, or something pyright already catches. List what you accepted and why in the pull request.
4. A mutant that makes code wait forever shows up as a timeout. That is a hang caught, not a gap.

Past examples in `docs/DECISIONS.md` show accepted survivors: the exact size of a boundary that cannot be tested safely, or the case of an SQL keyword.

## Next

Continue with [PM and worker workflow](/maintainers/pm-worker-workflow/).
