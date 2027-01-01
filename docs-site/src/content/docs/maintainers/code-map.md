---
title: "Code map"
description: "A guide to the source code by package, naming the key files so you know where to start reading or changing."
---

This page maps the code to the ideas in these docs. Every path is under `src/agentos/` unless it says otherwise. Use it to find where a behaviour lives before you change it. For why the packages are layered the way they are, read [Repository layout](/files/repository-layout/).

## Follow one task through the code

1. You type a message in `cli/app.py` (the terminal chat), `web/chat.py` (the browser) or `server/tasks.py` (an API call).
2. The task is built in `core/task.py`, and the loop in `core/agent.py` asks the model through an adapter in `models/`.
3. The model names a tool. `core/gate.py` decides: run, ask, or refuse. Nothing skips this step.
4. If it asks, `core/approval.py` waits for an answer from the user's own device. `core/pending.py` holds the waiting requests.
5. The tool runs (`tools/`), its output is wrapped as untrusted text, and the loop records each step in the audit log (`store/audit.py`).

## core: the rules, no input or output

| File | What it is |
|---|---|
| `core/agent.py` | The agent loop. Asks the model, runs tools through the gate, writes the audit records. |
| `core/gate.py` | The permission gate. Risk in, decision out. Read this first when you wonder "why did it ask?". |
| `core/shellrisk.py` | Reads a shell command line and gives it a risk tier. |
| `core/tools.py` | What a tool looks like (`Tool`, `Safe`, `Risky`, `Refused`) and the registry of tools. |
| `core/config.py` | The shape of `config.toml`, as pydantic models. It only parses text. |
| `core/settings.py` | The one list of settings: who may change each, and how a typed value is read. |
| `core/secrets.py` | A secret type that cannot print by accident, and the redactor that removes secrets from text. |
| `core/audit.py` | What an audit event looks like. |
| `core/grants.py` | Folder grants and the places that may never be granted. |
| `core/scheduler.py`, `core/schedule.py`, `core/orders.py` | Standing orders: the schedule language, and which order runs now. |
| `core/mcp.py`, `core/connectors.py`, `core/elicitation.py`, `core/google.py` | Rules for outside tool servers and Google's own. |
| `core/devices.py`, `core/pending.py` | Paired devices, tokens, and approvals waiting on devices. |
| `core/escape.py` | Writes out characters in outside text that could hide what it says. |

## store: the disk

`store/database.py` opens the SQLite file. `store/audit.py` is append-only: events can be added but never changed. `store/tasks.py`, `store/orders.py`, `store/logs.py`, `store/devices.py` and `store/connectors.py` hold the other tables. `store/configfile.py` is the only safe way to change `config.toml`, and `store/grants.py` writes the `[grants]` part. `store/debugzip.py` builds the debug zip.

## models: talking to providers

`models/http.py` is the one HTTP path, behind a small interface so tests need no network. `models/anthropic.py`, `models/gemini.py` and `models/openai_compatible.py` are the adapters (the last covers OpenAI and every provider that copies its protocol). `models/sse.py` reads streamed replies. `models/hosts.py` says which host each provider uses. There are no vendor libraries.

## tools: what the agent can do

| File | Tool or job |
|---|---|
| `tools/files.py`, `tools/writes.py`, `tools/search.py` | List, read, write, edit, delete, find by name, search text. |
| `tools/folders.py` | Allowed folders: the only way a path from the model becomes a file. |
| `tools/shell.py`, `tools/runner.py` | The shell tool and the client for the sandbox runner in `srt-runner/`. |
| `tools/notes.py` | Reads `AGENTOS.md` project notes. |
| `tools/about.py`, `tools/agentos.py` | The agent asks about Sakha itself, or runs its own jobs from chat. |
| `tools/skilltool.py` | `use_skill` and `propose_skill`. |
| `tools/mcpclient.py`, `tools/mcp_http.py`, `tools/mcpservers.py`, `tools/mcp.py` | The one client for outside tool servers, and how their tools look to the agent. |
| `tools/googleauth.py` | Google sign-in with your own OAuth client. |

## skills, evals, server, web, cli

- `skills/`: `skill.py` reads `SKILL.md`, `checks.py` validates a download, `library.py` installs and lists, `lock.py` keeps hashes, `fetch.py` and `gitclone.py` fetch.
- `evals/`: `cases.py` reads case files, `run.py` runs them, `replay.py` replays recorded replies, `grade.py` judges, `report.py` summarises. See [Evals](/maintainers/evals/).
- `server/`: `app.py` is the HTTP app, `auth.py` checks tokens, `tasks.py`, `approvals.py`, `events.py`, `metrics.py` are routes, `mcp.py` is Sakha as an MCP server.
- `web/`: `app.py` routes, `guard.py` host and forged-request checks, `session.py` pairing and cookies, `render.py` escapes every value put into a page, `templates/` and `static/` hold pages and the one script.
- `cli/`: `commands.py` is the entry point and dispatch, `usage.py` holds the table of commands, `app.py` is the terminal chat screen, `runtime.py` builds everything a chat needs, `home.py` finds the data folder, `settingsvc.py` changes settings for every channel, `serve.py` and `daemon.py` run the server.

## Other places

- `srt-runner/`: the Node program that runs commands in the sandbox. Its own tests run with `node --test`.
- `scripts/`: developer scripts, for example `check_licenses.py` and `mutation_targets.py`.
- `tests/`: mirrors the package, plus `tests/support/` for shared fakes and `tests/fixtures/` for recorded data.

## Next

Continue with [Add a tool](/maintainers/add-a-tool/).
