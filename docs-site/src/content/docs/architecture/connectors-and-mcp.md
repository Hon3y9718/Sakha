---
title: "Connectors and MCP"
description: "How outside tool servers are added, sandboxed and gated, and how other programs use Sakha as a server in return."
---

MCP, the Model Context Protocol, is a standard way for a program to offer tools to an agent. Sakha uses it in both directions. As a client it runs outside MCP servers (called connectors) and offers their tools to the agent. As a server it lets other agents send tasks to Sakha. Both directions go through the same gate and audit log as any other tool.

## Two directions

<svg role="img" viewBox="0 0 440 160" width="100%" style="max-width:440px" xmlns="http://www.w3.org/2000/svg">
<title>MCP in both directions</title>
<defs><marker id="cm" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Outside MCP server: tools offered (client side)</text>
<line x1="220.0" y1="40" x2="220.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#cm)"/>
<rect x="4" y="62" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Sakha agent: gate, audit, approval</text>
<line x1="220.0" y1="98" x2="220.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#cm)"/>
<rect x="4" y="120" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos mcp: other agent sends tasks (server side)</text>
</svg>

## Connectors: outside tools in

A connector is one entry under `[connectors.mcp.<name>]` in the config. There is one MCP client for all of them (`src/agentos/tools/mcpclient.py`) with two transports: a program run over standard input and output, or a streamable HTTPS address (`src/agentos/tools/mcp_http.py`). No outside MCP package is used.

How a connector is kept in check:

- **Added by you only.** `agentos connectors add` shows in plain words what will run, where, with which hosts and secrets, and asks. No model tool can add or change a connector.
- **Off until enabled.** Nothing starts until you add and enable it.
- **Sandboxed.** A program connector runs only inside the same `srt` sandbox as the shell. Its environment is scrubbed plus its own secrets. It may write only to its own folder under `.agentos-connectors/` and the folders listed for it, and reach only its listed hosts.
- **Launchers are pinned.** A program started through `npx` or `uvx` needs an exact version, fetched once when you add it and then run offline.
- **Tools are reviewed.** Each offered tool is fingerprinted. A new or changed tool stays off until you confirm it again (the chat command `/connectors`). Fingerprints are stored in the `fingerprints` table.
- **Risk is judged here, not by the server.** `core/connectors.py` reads the tool's name. Words such as send, pay, share or credentials always ask. A server that is not in `policy.trusted_external` asks for every call. A read-only hint from a server can only add a question, never remove one.
- **No delete tools.** A tool whose name reads as delete, trash or destroy, or that is marked destructive, is never registered from any server.
- **Output is data.** Results are capped at 16 KiB, text only, escaped, redacted and wrapped in the untrusted tags.
- **Secrets stay in the keychain.** They are read when that server starts and go only into that server's environment or requests.

Connectors are started by the terminal chat (`start_connectors` in `src/agentos/cli/runtime.py`, called from `src/agentos/cli/chat.py`) and stopped when it closes. Tasks from the headless server do not start them today.

Google Gmail, Drive and Calendar are just three such connectors, pointed at Google's own MCP servers, with a Google sign-in (`oauth = "google"`). Sakha never calls Google's REST APIs. See [Add a Google account](/workflows/add-google-account/).

## Sakha as an MCP server: other agents in

`agentos mcp` is a stdio bridge for another agent such as a coding tool. It reads a client token from `AGENTOS_CALLER_TOKEN` and talks to the running server's `POST /mcp` route (`src/agentos/server/mcp.py`). Only four high-level tools are exposed: `run_task`, `task_status`, `list_tasks` and `cancel_task`. The caller never gets raw shell, file or connector access.

- The caller is a `client` token. It sees and cancels only its own tasks.
- Each task it sends waits for your yes before it starts (`CLIENT_START_TOOL` in `core/agent.py`).
- Risky steps inside the task wait on the server's pending list and are answered only from your devices. The caller cannot approve (invariant 8).

## Key files

| File | Role |
|---|---|
| `src/agentos/core/mcp.py` | Reads and writes MCP messages. |
| `src/agentos/core/connectors.py` | Names, caps, fingerprints, risk and delete rules. |
| `src/agentos/tools/mcpservers.py` | Starts, reviews and stops the servers. |
| `src/agentos/cli/connectors.py` | The `agentos connectors` command. |
| `docs/design/mcp.md` | The full client design. |

## Next

Continue with [The scheduler](/architecture/scheduler/).
