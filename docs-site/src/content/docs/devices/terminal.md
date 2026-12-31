---
title: "Terminal"
description: "The command line on the machine where Sakha runs: chat, tasks, and managing the server and its devices."
---

The terminal is the first and most direct client. Running `agentos` on a machine opens a chat that runs the agent on that same machine. The same terminal is where you start the server and pair other devices.

## What you can do

| Goal | Command |
| --- | --- |
| Chat | `agentos` |
| One task, print the reply | `agentos run "say hello"` |
| List recent tasks | `agentos tasks` |
| Show what happened in a task | `agentos audit TASK_ID` |
| Start, stop and check the server | `agentos serve`, `agentos stop`, `agentos status` |
| Pair, list and stop devices | `agentos devices add laptop --kind device`, `agentos devices list`, `agentos devices revoke laptop` |
| Show the server's figures | `agentos monitor` |

Risky actions stop and ask you in the terminal. You see the exact action and answer yes or no there.

## What is special about the console

The terminal on the server machine is the console. Some things are only possible there, and that is on purpose:

- Making a pairing code. A device can pair only when someone at the console starts it.
- Setting `server.listen`. A device or the chat cannot widen who can reach the server.

## What it cannot do

- It has no screen access on a headless server. A server in headless mode has no desktop, so there is no hands layer there.
- It does not let another program approve for you. Only you, typing in the terminal, answer.

<svg viewBox="0 0 560 120" role="img" aria-labelledby="t11" xmlns="http://www.w3.org/2000/svg">
<title id="t11">The terminal talks to the agent and the server on the same machine</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="150" height="60" rx="8"/>
<rect x="210" y="30" width="150" height="60" rx="8"/>
<rect x="410" y="30" width="140" height="60" rx="8"/>
<path d="M160 60H208"/><path d="M202 55l6 5-6 5"/>
<path d="M360 60H408"/><path d="M402 55l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="85" y="65">Terminal</text><text x="285" y="65">Agent loop</text><text x="480" y="58">Tools,</text><text x="480" y="76">audit log</text>
</g>
</svg>

To use a terminal on another computer, see [Remote CLI](/devices/remote-cli/).

## Next

Continue with [Web](/devices/web/).
