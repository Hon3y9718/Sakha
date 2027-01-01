---
title: "What is Sakha"
description: "What Sakha does, the two ways it runs, and the rules that hold in every feature."
---

Sakha is an open-source runtime for agents that do tasks on your behalf. You talk to it by text in a terminal or browser, it uses tools such as files, a sandboxed shell and outside connectors, and it stops to ask you before anything risky. It is written in Python and licensed Apache-2.0.

The command and package are still named `agentos` while the rename is finished, so you will see that name in commands and in the data folder `~/.agentos`.

## Two ways to run it

- **Local.** It runs on your computer. You open the chat with `agentos`. Controlling the Mac itself is planned.
- **Headless.** It runs on a Linux server with no screen. Agents, connectors and standing orders live there. Your computer and, later, a phone connect to it.

Both are the same program. `agentos serve` starts the server, and the same code runs either way.

## What it can do today

- Chat in the terminal, or run one task with `agentos run`.
- Read, search, write and edit files in folders you allow.
- Run shell commands inside a sandbox, with risk tiers deciding what asks first.
- Keep an audit log of every agent action.
- Run standing orders on a schedule.
- Add outside tools through MCP servers with `agentos connectors`.
- Serve a web page and a task API, and pair devices to it.
- Act as an MCP server for other agents through `agentos mcp`.

## Rules that never bend

1. Agents act only on your command or a standing order you made.
2. Risky actions always need your approval.
3. Every action is written to the audit log.
4. Secrets never appear in code, logs, docs or prompts sent to models.
5. Only you can approve. No API caller or sub-agent can.

The full list is on [Invariants](/safety/invariants/).

## Where to go

| If you want | Read |
|---|---|
| The ideas and words | [Concepts](/start-here/concepts/) |
| The honest limits | [What Sakha is not](/start-here/what-sakha-is-not/) |
| How it is built | [Big picture](/architecture/big-picture/) |

## Next

Continue with [Install on a Mac](/get-started/install-mac/).
