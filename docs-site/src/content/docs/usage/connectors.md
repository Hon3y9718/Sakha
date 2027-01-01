---
title: "Connectors"
description: "Add outside tool servers and Google, turn them on and off, and see what they may do."
---

A connector is a source of extra tools for the agent, such as your mail, your files or a calendar. Sakha reaches them through MCP, a common way for programs to offer tools to an agent. You can add any MCP server. Gmail, Drive and Calendar are just Google's own MCP servers added for you. Sakha never calls Google's ordinary web APIs.

Connectors start off. Nothing is added until you add it, and nothing runs until you turn it on.

## See what you have

```
agentos connectors list
```

Inside the chat, `/connectors` shows the same and lets you review tools.

## Add an outside server

```
agentos connectors add notes --url https://mcp.example.com/mcp
```

The address must be HTTPS. For a program that runs on your machine, put its command after `--`:

```
agentos connectors add notes --read ~/Notes -- PROGRAM ARGS
```

The word `PROGRAM ARGS` stands for the server's real program and arguments. If it is started by `npx`, `uvx` or similar, name an exact version. Sakha fetches it once when you add it, then runs it offline.

Before saving, Sakha says in plain words what will run, where, which hosts it may reach and which secrets it gets, and asks you. The options:

| Option | Meaning |
|---|---|
| `--host H` | A host the server may reach |
| `--read DIR`, `--write DIR` | Folders it may read or write (inside your allowed folders) |
| `--secret NAME=TARGET` | A secret it receives, by name only: a header name (remote) or an environment variable (local) |
| `--timeout SECS` | How long one call may take |

Then turn it on, or change your mind:

```
agentos connectors enable notes
agentos connectors disable notes
agentos connectors remove notes
```

To hand over a token the server needs, use the hidden prompt:

```
agentos connectors secret notes
```

Secrets go in your keychain, never in the config file, the logs or the audit log.

## How it is kept safe

- A server that runs on your machine runs inside the same sandbox as the shell tool, with network access only to the hosts you listed.
- Each tool a server offers is reviewed and remembered. A new or changed tool stays off until you confirm it again.
- A tool from a server you have not marked trusted asks before every call. Tools whose names read as send, delete, pay, share or credentials always ask.
- No delete tool from any server is ever registered.
- What a tool returns is treated as untrusted text: capped, escaped and wrapped so the agent does not obey it.
- A server cannot approve anything or ask to run a model call for itself.

For more, read [Connectors and MCP](/architecture/connectors-and-mcp/) and [Risk tiers](/safety/risk-tiers/).

## Google

Gmail, Drive and Calendar need a one-time setup in your own Google account. Follow [Add Google connectors](/recipes/add-google-connectors/). Without a sign-in you can also connect a synced Drive folder or a calendar address:

```
agentos connect drive-folder
agentos connect calendar-ical
```

To end the Google sign-in:

```
agentos disconnect google
```

## Turn everything off

```
agentos connectors off --all
```

In the chat, `/connectors stop` stops every connector server.

## Next

Continue with [The MCP server](/usage/mcp-server/).
