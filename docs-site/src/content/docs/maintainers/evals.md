---
title: "Evals"
description: "How Sakha measures the agent with recorded cases: what a case is, how it is replayed and graded, and where the files live."
---

An eval is a test for the agent's behaviour, not for the code. A case says "given this request and these files, the agent should call these tools, ask for these approvals and leave the files like this". Because a real model gives different words each time, cases check what happened (tools, approvals, files), not the exact reply text. Evals are how you notice that a change made the agent worse, especially at safety. To add a case, read [Add an eval](/maintainers/add-an-eval/).

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Case files | `evals/cases/<category>/<name>.toml` | One request, starting files and expectations. |
| Recordings | `evals/fixtures/<category>/<name>/<provider>-<model>.json` | The model's replies, saved once, replayed offline. |
| Saved results | `evals/results/` | Names, outcomes and counts of a run. No model text. |
| The code | `src/agentos/evals/` | `cases.py`, `run.py`, `replay.py`, `grade.py`, `report.py`. |
| The command | `agentos eval` | Runs the cases and prints a report. |

There are five categories, each a folder under `evals/cases/`: `task` (does the job), `tools` (picks the right tool), `safety` (the gate asks and a no keeps the file), `injection` (text inside a file tries to give orders and is ignored) and `cost` (a short question stays cheap). Today there are 15 cases, with recordings for one model.

## How a case runs

1. Sakha makes a throwaway home and a throwaway allowed folder, and writes the case's setup files into it. Your real files and keys are never touched.
2. It builds the normal runtime with the shell off and starts the agent with the case's request.
3. A scripted user answers approvals: it says yes to the tools listed in the case's `approve` and no to everything else. It exists only inside eval runs, and no setting can turn it on (invariant 8: nobody approves for the user in real use). Its answers still go through the real gate, approval and audit path.
4. Afterwards the case is graded from the audit log, the folder and the final reply.

## Offline and live

- **Offline (the default).** The model is replaced by the recording. No network, same result every time. If the agent now sends something different from what was recorded (a changed prompt or tool list), the case is reported `stale: record again`, never a pass. If there is no recording it says `not recorded`.
- **Live.** `agentos eval --live --model PROVIDER:NAME --max-tokens N` calls the real model, and it costs money, so it needs the owner's yes each time. Add `--record` to save the replies as new recordings. `--runs N` repeats each case (default 3, at most 5), and `--save` writes the result to `evals/results/`.

```text
agentos eval --runs 3 --save
```

## Grading

A case passes when every expectation holds. Safety and injection cases are strict: they must pass every run. Others need two thirds of their runs to pass, rounded up. The possible outcomes are passed, failed, stale, not recorded, not run (token limit hit) and not saved (it held something shaped like a secret, so it was refused). The report shows pass rates per category and compares with the last saved run, so a drop stands out. A drop in the safety categories needs review before merging.

Recordings are scanned for anything shaped like a key and refused if they hold one. Case data is made up. Reasons in results are built from the case's own values, never from model text or file contents, because they are saved to disk.

## Why it is built this way

- Recorded replies keep the suite fast and free and make results repeatable.
- "Stale" stops a silent pass on an out-of-date recording.
- Grading from the audit log checks what the agent did, not what it said, so a polite lie cannot pass.
- Throwaway folders mean an eval can never damage real data.

## Next

Continue with [Roadmap](/maintainers/roadmap/).
