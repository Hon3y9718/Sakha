---
title: "Terminal chat"
description: "Open the chat, type a task, and learn the keys and slash commands."
---

The terminal chat is the main way to use Sakha on your own computer. You type `agentos`, write what you want done, and the agent answers and uses its tools. Anything risky stops and asks you first. This page covers starting the chat, the keys, the slash commands and the one-off `agentos run`.

## Start it

```
agentos
```

The first time, Sakha walks you through choosing a model and adding a key. To do that step by itself, run `agentos setup` (or `agentos setup --check` to only look). The key is your own key from a model provider; see [Model key](/safety/model-key/).

For a single task without opening the chat:

```
agentos run "summarise my notes"
```

Give `-` as the text and `agentos run` reads the task from standard input.

## Keys

| Key | What it does |
|---|---|
| Enter | Sends the message |
| `\` then Enter, Ctrl+J, Shift+Enter or Alt+Enter | Adds a new line |
| Esc | Stops the running task |
| Ctrl+C | Interrupts, then clears the box, then (pressed twice) exits |
| Ctrl+D | Exits when the box is empty (pressed twice) |
| Up and Down | Bring back what you sent before |
| Ctrl+R | Searches that history |
| Ctrl+O | Shows every tool call in full |
| Ctrl+A | Shows or hides the agents panel |

If you press Enter while a task runs, your message waits in a queue (at most 5).

## Special first characters

- `/` starts a slash command (table below), or runs a skill with `/<skill-name> your prompt`. See [Skills](/usage/skills/).
- `@` with part of a path lists files. Tab inserts the path as text. Nothing is read until the agent reads it.
- `!` with a command runs it yourself in the sandboxed shell, then asks whether the agent may see the output.

## Slash commands

| Command | What it does |
|---|---|
| `/help` | Shows the commands and keys |
| `/status` | Shows the model, folders, tools and where the key came from |
| `/keys` | Adds an API key (used from the next start) |
| `/model` | Picks the provider and model, or `/model provider:name` |
| `/tasks`, `/audit`, `/logs` | Same as the commands of those names; see [Logs and the audit log](/operations/logs-and-audit-log/) |
| `/skills` | Lists, installs and manages skills |
| `/folders` | Lists, adds and removes the folders Sakha may use |
| `/orders` | Lists, adds, pauses, resumes and deletes [standing orders](/usage/standing-orders/) |
| `/connectors` | Shows outside tool servers; `/connectors stop` stops them all |
| `/agents` | Shows or hides the agents panel |
| `/clear` | Starts a new conversation |
| `/exit` or `/quit` | Leaves |

:::caution
Never paste an API key into the chat. What you type is saved in the history. Use `/keys` or `agentos keys`, which ask in a hidden prompt.
:::

## When Sakha asks

A dialog shows the exact action and waits. Only you can answer it. Read [Approvals](/usage/approvals/).

:::note[Arrives with v0.0.1]
The command will be called `sakha` instead of `agentos`. The keys, slash commands and prompts stay the same.
:::

## Next

Continue with [The web page](/usage/web-page/).
