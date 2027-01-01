---
title: "The headless server"
description: "What `agentos serve` starts: one HTTP process with device tokens, a task runner, a pending-approvals list and the web pages."
---

The headless server is the same Sakha runtime with no screen, plus an HTTP front door. You start it with `agentos serve`. Paired devices and programs send tasks to it, follow them live, and answer approvals. It is meant for a VPS, but it runs on a Mac too.

## Who talks to what

<svg role="img" viewBox="0 0 420 218" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Callers and the server</title>
<defs><marker id="hs" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Browser, paired computer, MCP client</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#hs)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Bearer token check, failure limiter</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#hs)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Tasks, approvals, events, web pages</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#hs)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Runtime: agent, gate, stores</text>
</svg>

## What starts

`agentos serve` (code in `src/agentos/cli/serve.py` and `src/agentos/cli/daemon.py`) works in three modes.

| Command | Effect |
|---|---|
| `agentos serve` | Starts the server detached in the background, waits until it is ready and prints where it listens. |
| `agentos serve --foreground` | Runs it in this terminal. This is what a systemd service uses. |
| `agentos serve --logs` | Shows the end of the server log, the file server.log in the data folder. |

A lock file named server.pid keeps one server per data folder. `agentos status` reads it and `agentos stop` ends the server. When the server stops, tasks still running are cancelled and recorded as "server stopping". If the process crashed instead, the next start marks those tasks failed with "server stopped". Nothing resumes on its own.

## Where it listens

The address must be this machine, a Tailscale address (100.64.0.0/10), or a private network address. A public address, `0.0.0.0`, `::` or a hostname is refused when the config is read (`ServerConfig` in `src/agentos/core/config.py`). The defaults are `server.listen` of `127.0.0.1` and `server.port` of 8765. `server.listen` can be changed only in the config file on the console, never over the network. Why: the API must never be reachable from the open internet by accident. For a public address you put a reverse proxy with TLS in front, see [nginx and TLS](/networking/nginx-tls/).

## Routes

`create_app` in `src/agentos/server/app.py` assembles the routes, and each group lives in its own file.

| Route | File | Who |
|---|---|---|
| `POST /pair` | `server/auth.py` | Anyone with a valid one-time code. |
| `POST /tasks`, `GET /tasks`, `GET /tasks/{id}`, `POST /tasks/{id}/cancel` | `server/tasks.py` | A device sees all tasks. A client sees only its own. |
| `GET /approvals`, `POST /approvals/{id}` | `server/approvals.py` | Devices only. |
| `GET /events` | `server/events.py` | A live stream. A client never sees approval events. |
| `POST /mcp`, `GET /me` | `server/mcp.py` | Paired callers. |
| `GET /metrics`, `GET /health` | `server/metrics.py` | Paired callers. |
| web pages | `web/` | A browser with a paired cookie. |

## Tokens and the two kinds of caller

A pairing code is made on the server's console with `agentos devices add NAME --kind device|client`. The caller swaps it once for a token. The server keeps only a SHA-256 hash of the token and code in `devices.db`, and the token is shown once. Requests carry `Authorization: Bearer <token>`.

- A `device` is your own desktop, browser or phone. It may answer approvals.
- A `client` is another program, such as an MCP client. It can send tasks but can never answer an approval, including its own (invariant 8). Each task it sends waits for your yes before it starts.

Bad tokens and codes are slowed down, then refused: ten failures from one address within ten minutes lock that address out for fifteen. Every failure gets the same empty 401 answer.

## Limits

`server.max_running_tasks` (default 2), `server.max_tasks_per_client`, `server.approval_timeout_secs` (default 900) and `server.daily_token_budget` stop one caller from using everything. A refused task gets a plain status: 429 for a limit, 503 when busy.

Standing orders are not run by the server process today. They run inside the terminal chat while it is open. See [The scheduler](/architecture/scheduler/).

:::note[Arrives with v0.0.1]
A Docker install, a public web address setting and a hosted address are planned. Today the server is the host install and a reverse proxy you set up yourself.
:::

## Next

Continue with [Data and storage](/architecture/data-and-storage/).
