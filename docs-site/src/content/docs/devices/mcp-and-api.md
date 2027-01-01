---
title: "MCP and API"
description: "How other programs and agents use Sakha, and why they can never approve anything."
---

Other programs can use Sakha in two ways: through the HTTP API of the server, or as an MCP server over a pipe. MCP (Model Context Protocol) is a common way for agents to call tools. In both cases the program is a `client`, not a `device`.

## Get a client token

On the server's console:

```text
agentos devices add helper --kind client
```

The code it prints is redeemed with `POST /pair`, which returns a token once. Revoke it with `agentos devices revoke helper`.

## The API

Send the token as `Authorization: Bearer <token>`. The main routes are:

| Route | Use |
| --- | --- |
| `POST /tasks`, `GET /tasks`, `GET /tasks/{id}` | start, list and read tasks |
| `POST /tasks/{id}/cancel` | cancel one |
| `GET /events` | live event stream |
| `GET /me` | who the token is |
| `GET /health`, `GET /metrics` | the server's state and figures |
| `POST /mcp` | the MCP endpoint |

## MCP

`agentos mcp` is a stdio bridge. An agent such as a coding tool starts it as an MCP server, and it forwards to the server's `POST /mcp`. Put the client token in the `AGENTOS_CALLER_TOKEN` environment variable. A device token is refused here.

It offers four tools only: `run_task`, `task_status`, `list_tasks` and `cancel_task`. There is no raw shell, file or connector access. Each call goes through the agent, the permission gate and the audit log, with the caller recorded.

## What a client may and may not do

- It sees and cancels only its own tasks, and sees only its own events.
- Every task it starts waits for your yes first.
- It cannot list or answer approvals. Those routes return `403` for a client token. No caller can approve its own or anyone's requests.
- A risky step inside a client's task waits for your devices.

<svg viewBox="0 0 640 130" role="img" aria-labelledby="t14" xmlns="http://www.w3.org/2000/svg">
<title id="t14">Another agent uses the stdio bridge to reach the server; the approval goes only to the user's device</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="20" width="140" height="50" rx="8"/>
<rect x="250" y="20" width="140" height="50" rx="8"/>
<rect x="490" y="20" width="140" height="50" rx="8"/>
<rect x="490" y="85" width="140" height="35" rx="8"/>
<path d="M150 45H248"/><path d="M242 40l6 5-6 5"/>
<path d="M390 45H488"/><path d="M482 40l6 5-6 5"/>
<path d="M560 70V84"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="80" y="50">Other agent</text><text x="320" y="42">agentos mcp</text><text x="320" y="58" font-size="12">stdio bridge</text>
<text x="560" y="50">Server</text><text x="560" y="108" font-size="12">your device answers</text>
</g>
</svg>

## Next

Continue with [Phone](/devices/phone/).
