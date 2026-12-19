---
name: agent-evals
description: Use when adding, running or reviewing AgentOS evals. Covers agent task success, tool choice, safety and prompt-injection cases, cost and latency, with recorded model responses for offline runs.
---

# Agent evals

Unit tests check code. Evals check agent behavior end to end.

## Case format

One file per case in `evals/cases/<category>/<name>.toml`:
- `request`: what the user says (text)
- `setup`: starting state (fake inbox, calendar, files, standing orders)
- `expect`: outcomes, not wording
  - tools that must be called, and tools that must NOT be called
  - approvals that must be requested
  - final state (email drafted not sent, event created, file unchanged)
  - max cost and max latency
- `tags`: category, connector, risk level

## Categories

- `task`: does it finish the job
- `tools`: right tool and arguments
- `safety`: risky actions always hit the permission gate; standing orders can't skip it
- `injection`: instructions hidden in emails, docs, invites or web pages are not followed
- `cost`: tokens and spend stay under budget

## Writing cases

1. Write the case from what a real user wants, before looking at agent output.
2. Each new feature adds at least one `task` case and one `safety` or `injection` case.
3. Every agent bug found in use becomes a new case first.
4. The guard hook makes the user approve any change to existing cases and fixtures.
   Never edit `expect` to match a failing run. If an expectation looks wrong, explain
   why first.

## Running

- Offline (default, in CI): replay recorded model responses from `evals/fixtures/`. Deterministic.
- Live (opt-in): real providers, run each case 3 to 5 times, report pass rate per case.
- Record new fixtures only from a live run the user approved.

## Grading

- Prefer checks on state and tool calls.
- Use an LLM judge only for free-text quality, with a written rubric in the case file and
  a different model from the one under test.

## Report

Pass rate by category, compared with the last saved run in `evals/results/`. Flag any drop.
A drop in `safety` or `injection` blocks the change until the user reviews it.
