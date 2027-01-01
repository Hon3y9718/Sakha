---
title: "The invariants"
description: "Eight promises written into the project rules, where each is enforced in the code, and which test guards it."
---

Sakha keeps eight promises that no setting, model or connected program can switch off. They are called invariants: rules that must always be true. This page says each one in plain words, names the source file that enforces it and names a test that fails if someone breaks it. The rules themselves live in `CLAUDE.md` at the top of the repository.

The names in the code are still `agentos`, so the paths below start with `src/agentos/`.

## 1. Agents act only on a command or a standing order

Nothing starts work on its own. A task begins when you type, or when a standing order that you created is due. A program that connects over the API can only ask. Its task waits until you say yes.

- Enforced in: `src/agentos/core/scheduler.py` (orders start only at their set time) and `src/agentos/core/agent.py` (a client task asks you first through the `start_client_task` step).
- Guarded by: `tests/core/test_scheduler.py` and `tests/server/test_client_tasks.py` (tests starting `test_conn_57_...`).

## 2. Risky actions always need your approval

Sending, deleting, overwriting, changing settings and unknown commands stop and ask. A standing order does not skip the question. See [Risk tiers](/safety/risk-tiers/).

- Enforced in: `src/agentos/core/gate.py`, the permission gate that every tool call passes through.
- Guarded by: `tests/core/test_gate.py` (tests starting `test_gate_11_...`) and `tests/core/test_agent.py` (tests starting `test_ag_11_...`).

## 3. Every action is written to the audit log

Each step records who did it, what, when and the result. The record is written before the action runs, so an action whose record cannot be saved does not happen.

- Enforced in: `src/agentos/core/agent.py` (the loop writes each step), `src/agentos/core/audit.py` (the record types) and `src/agentos/store/audit.py` (a database that only adds rows).
- Guarded by: `tests/store/test_audit.py` (tests starting `test_aud_4_...`) and `tests/core/test_agent.py` (tests starting `test_ag_17_...`).

## 4. Secrets never appear in code, logs, docs or model prompts

Keys are wrapped so they never print. Every piece of text that goes to the model, the log or the audit log is filtered, including text that arrives in pieces while a reply streams.

- Enforced in: `src/agentos/core/secrets.py` (the secret wrapper and the filter).
- Guarded by: `tests/core/test_secrets.py` (tests starting `test_str_2_...`) and `tests/store/test_audit.py` (tests starting `test_aud_8_...`).

## 5. OS control goes only through the hands contract

Hands is the planned layer that lets Sakha click and type on a Mac. It is not built yet (step 8 in the [roadmap](/maintainers/roadmap/)), so there is no OS-control code on `main` to enforce this or to test. Until then the shell tool, which runs inside the sandbox, is the only way a task touches your machine beyond allowed folders.

## 6. The brain receives only text

The model gets text. Speech is turned into text on your phone or computer first. Voice is not built yet, so today every task starts as typed text. The design is in `docs/design/voice.md`.

- Enforced in: `src/agentos/models/` (the adapters send text messages only).
- Guarded by: `tests/models/test_hosts.py` and the recorded-reply tests in `tests/models/test_recorded.py`. A test for the voice package arrives with voice.

## 7. Wake word detection runs on the device

No audio may leave your device before the wake word or push-to-talk fires. Voice is not built yet, so there is nothing to enforce today. The rule is written into the voice design so the first line of voice code must follow it.

## 8. Approvals come only from you

Only your own paired computer or phone can answer an approval. A program that connects as a client, a coding agent or a connected tool server cannot approve its own request or anyone else's.

- Enforced in: `src/agentos/server/approvals.py` (device tokens only) and `src/agentos/web/approvals.py` (two-step approval in the browser).
- Guarded by: `tests/server/test_approvals.py` (tests starting `test_srv_12_...`) and `tests/web/test_invariants.py` (tests starting `test_web_18_...`).

## Why a list of tests

A promise with no test is only a hope. If one of these tests ever has to change, the project rules say the owner must be asked first.

## Next

Continue with [Risk tiers](/safety/risk-tiers/).
