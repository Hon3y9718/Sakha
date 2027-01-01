---
title: "The big picture"
description: "The layers of the code, what may import what, and the handful of rules that shape every part."
---

Sakha is one Python program with a small, strict centre. The centre decides what an agent may do, and everything that touches the outside world sits in layers around it. This page shows the layers, who may depend on whom, and why the split exists. Read it first, then follow one request through it on the next page.

## The layers

<svg role="img" viewBox="0 0 420 218" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Layers of Sakha, top to bottom</title>
<defs><marker id="bp" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">cli, server, web: the ways in</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#bp)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">tools, models, skills: the outside world</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#bp)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">store: SQLite files on disk</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#bp)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">core: types, gate, agent loop (no I/O)</text>
</svg>

Each box is a package under `src/agentos/`:

| Package | What it holds |
|---|---|
| `core/` | Plain types, the config model, the permission gate, secret redaction, the agent loop, the scheduler rules. It does no network or disk work. |
| `store/` | The SQLite files: audit log, tasks, orders, devices, logs, and the config file writer. |
| `models/` | One small HTTP adapter per model provider. No vendor SDKs. |
| `tools/` | The file tools, the shell tool, the runner client and the MCP client. |
| `skills/` | Skill files: parser, lock file, install, catalogue. |
| `cli/` | The `agentos` command, the terminal chat, the wizards and the server launcher. |
| `server/` | The headless HTTP API: tasks, approvals, pairing, events, metrics, the MCP endpoint. |
| `web/` | The browser pages, served by the same server. |

## The one hard rule: core is at the bottom

`agentos.core` never imports `store`, `models`, `tools`, `cli` or `skills`. It also never imports anything that opens a socket, a file, a database or a process: `socket`, `httpx`, `sqlite3`, `os`, `pathlib`, `subprocess` and the like are banned there. The rule lives in `src/agentos/core/ruff.toml`, and `tests/core/test_architecture.py` runs that ruff configuration over core and over a sample file that breaks every rule, so the check cannot silently stop working.

Why it is built this way:

- The code that decides what is allowed can be tested with no disk, no network and no clock. The tests are fast and exact.
- A bug in a model adapter or a file tool cannot reach into the gate, because the gate cannot even import them.
- The outside layers are handed what they need as arguments. For example `create_app` in `src/agentos/server/app.py` takes the stores and the task runner as parameters and opens nothing itself.

## The shapes that repeat

- **Frozen data.** Core types are frozen dataclasses or enums. `pydantic` appears only at boundaries: the config file, model API JSON and the runner protocol.
- **Protocols for the outside.** Core defines what it needs, for example `ModelProvider` in `core/models.py`, `AuditLog` in `core/audit.py` and `Approver` in `core/approval.py`. The outer layers supply the real thing, and tests supply a fake one.
- **Decisions as data.** The gate returns `Allow`, `NeedsApproval`, `NeedsGrant` or `Reject`. The scheduler returns `Start` and `Skip`. The caller acts and records.

## The rules the layers protect

These come from `CLAUDE.md` and are described on [Invariants](/safety/invariants/):

1. Agents act only on a user command or a standing order the user made.
2. Risky actions always need approval, and standing orders do not bypass that.
3. Every action goes to the audit log.
4. Secrets never reach code, logs, docs or prompts sent to a model.
5. Approvals come only from the user's own devices. No caller and no sub-agent can approve.

:::note[Arrives with v0.0.1]
The command, package and config names change from `agentos` to `sakha` with the rename. The folder layout under `src/` is described here as it is today.
:::

## Next

Continue with [One task, end to end](/architecture/one-task/).
