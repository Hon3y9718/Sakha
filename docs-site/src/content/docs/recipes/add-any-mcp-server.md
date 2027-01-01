---
title: "Add any MCP server"
description: "Add a remote or local MCP server as a connector, check what it may do, and turn it on."
---

Any server that speaks MCP can give Sakha more tools. This recipe adds one, reviews it and turns it on. Nothing is added until you answer a question, and a new server starts off. Background is in [Connectors](/usage/connectors/).

Pick a server you trust. Its tools run on your behalf, and what they return is treated as untrusted text.

## Option A: a remote server

A remote server has an HTTPS address.

```
agentos connectors add notes --url https://mcp.example.com/mcp
```

Use your own name in place of `notes` (letters, digits and hyphens) and the server's real address. The address must start with `https://`. A remote server may reach only its own host, with no redirects.

If it needs a token, say which secret it expects:

```
agentos connectors add notes --url https://mcp.example.com/mcp --secret NOTES_TOKEN=X-Api-Key
```

The part after `--secret` is `NAME=TARGET`. `NAME` is the name Sakha keeps the value under in your keychain. `TARGET` is where the server receives it: the header name for a remote server, or the environment variable a local program reads. Then give the value in a hidden prompt:

```
agentos connectors secret notes
```

The value goes to your keychain. It is never in the config file, a log or a prompt.

## Option B: a local program

A local server is a program Sakha starts itself. Put its command after `--`:

```
agentos connectors add files --read ~/Notes -- PROGRAM ARGS
```

Replace `PROGRAM ARGS` with the real program and its arguments, as a list of words, not a shell line. When the program is started through a launcher such as `npx` or `uvx`, use an exact version, for example a package pinned to `1.2.3`. Sakha fetches it once at `add` with only the package registry allowed, then runs it offline and never updates it by itself.

The program runs inside the same sandbox as the shell tool. It can write only to its own state folder and to the folders you list with `--write`. It can read only what you list with `--read`. The folders must be inside your allowed folders. Use `--host H` for each outside host it needs, and `--timeout SECS` to cap one call.

## What Sakha shows before saving

It says in plain words what will run, where, which hosts it may reach and which secrets it gets, and waits for your yes. Read it. If something is surprising, answer no.

## Turn it on and review its tools

```
agentos connectors list
agentos connectors enable notes
```

The first time the server's tools are used, Sakha shows each tool for review and remembers it. In the chat, `/connectors` lets you review them. A tool that is new or has changed stays off until you confirm it again.

## Try it

Ask the agent to use a tool the server offers. Tools appear under the server's name, as `notes__toolname`. Unless you mark a server trusted, every call asks first, and tools whose names read as send, delete, pay, share or credentials always ask.

## Stop or remove it

```
agentos connectors disable notes
agentos connectors remove notes
agentos connectors off --all
```

The last turns every connector off. In the chat, `/connectors stop` does the same for running servers. Every add, change and call is in the audit log; see [Logs and the audit log](/operations/logs-and-audit-log/).

## Next

Continue with [Write a skill](/recipes/write-a-skill/).
