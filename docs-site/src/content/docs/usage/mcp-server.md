---
title: "The MCP server"
description: "Let another agent, such as a coding agent, hand tasks to Sakha without being able to approve them."
---

Sakha can act as an MCP server. MCP is a common way for one program to offer tools to an agent. Turned this way round, another agent (for example Claude Code) can give Sakha a task and read the result. That agent is a client of Sakha. It is never trusted to approve anything: you approve, on your own device.

## The four tools

The server offers only four high-level tools, never raw shell, file or connector access.

| Tool | What it does |
|---|---|
| `run_task` | Starts a task for you. It waits for your yes before it begins, and returns its id at once |
| `task_status` | Reads the state and reply of one of the caller's own tasks |
| `list_tasks` | Lists the caller's newest tasks |
| `cancel_task` | Cancels one of the caller's running tasks |

A client sees and cancels only its own tasks, not your chat tasks. Every task it starts goes through the agent, the permission gate and the audit log, with the client recorded as the actor.

## How a client connects

```text
other agent  --stdio-->  agentos mcp  --HTTP POST /mcp-->  Sakha server
                                              |
                                  you approve on your own device
```

1. The server runs (`agentos serve`).
2. You make a client token for the caller (`agentos devices add NAME --kind client`) and it is redeemed once.
3. The other agent starts `agentos mcp` as its MCP command, with the token in the environment variable `AGENTOS_CALLER_TOKEN`.
4. `agentos mcp` checks that the token is a client token (a device token is refused) and then passes each message to the server's `/mcp` address. The address of the server comes from the setting `mcp.server`.

The step-by-step version, with Claude Code as the example, is in [Connect Claude Code](/recipes/connect-claude-code/).

## You stay in control

- Every task a client starts waits for your yes before it starts. The request appears where approvals appear: the chat, the web page or `agentos remote approvals`.
- Risky steps inside that task ask as usual, and only a paired device of yours can answer.
- A client token can never answer an approval. A coding agent cannot approve its own work.
- Each client is limited to `server.max_tasks_per_client` running tasks at once (2 by default).
- Remove access at any time:

```
agentos devices list
agentos devices revoke NAME
```

Revoking stops the token on its next request. Tokens are stored only as a hash.

## Check what it did

```
agentos tasks
agentos audit TASK_ID
```

The audit shows the client as the actor, the question that started the task and every answer.

## Other ways in

There is also a web address for programs with the same client tokens; see [MCP and API](/devices/mcp-and-api/). For the design, read [Headless server](/architecture/headless-server/).

:::note[Arrives with v0.0.1]
Opening the server to other agents over a public HTTPS address is planned. Today the server listens only on a private address.
:::

## Next

Continue with [Config and settings](/usage/config-and-settings/).
