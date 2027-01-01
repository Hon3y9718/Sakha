---
title: "Connect a client"
description: "The ways to talk to Sakha: terminal, web page, remote command line, MCP clients, and the phone that is still planned."
---

A client is any program you use to talk to Sakha. Some run beside it on the same machine, and some reach a server over the network. This page lists each one and the commands to connect it.

## Start the server

Clients other than the plain terminal chat talk to the server. Start it in the background:

```
agentos serve
```

It prints the address it runs at. `agentos status` shows whether it runs and where, and `agentos stop` ends it. The chat can also start it for you, because `server.start_with_chat` is on by default.

## Pair a device

A client that may answer approvals is a device. Make a one-time code on the server:

```
agentos devices add laptop --kind device
```

A code made with `--kind client` cannot approve anything. `agentos devices list` shows what is paired and `agentos devices revoke laptop` ends one at once. See [Pairing and tokens](/networking/pairing-and-tokens/).

## The clients

| Client | How | Page |
|---|---|---|
| Terminal chat | Run `agentos` on the same machine. | [Terminal](/devices/terminal/) |
| Web page | Open the address that `agentos serve` prints in a browser, then type the pairing code. | [Web](/devices/web/) |
| Remote command line | `agentos remote add` with the server address, then `agentos remote run` and `agentos remote approvals`. | [Remote CLI](/devices/remote-cli/) |
| MCP clients | Run `agentos mcp` as a stdio server. It reads a client token from `AGENTOS_CALLER_TOKEN`. | [MCP and API](/devices/mcp-and-api/) |
| Phone | The Flutter app is planned. `agentos pair` already shows a code and a QR code and waits. | [Phone](/devices/phone/) |

## Remote example

```
agentos remote add http://100.101.102.103:8765
agentos remote run "check my calendar"
agentos remote approvals
```

The first command asks for the pairing code from the server. The token it gets is kept in your keychain only.

## How the network path works

On one machine the address is `127.0.0.1`. Between machines use Tailscale or an SSH tunnel, or put nginx with TLS in front. The server never listens on a public address itself. See [What listens where](/networking/what-listens-where/).

## Next

Continue with [Terminal chat](/usage/terminal-chat/).
