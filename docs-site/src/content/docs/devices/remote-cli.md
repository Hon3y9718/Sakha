---
title: "Remote CLI"
description: "Use a terminal on one computer to run tasks on a server somewhere else."
---

The remote CLI lets a computer be a paired device of a server. You type on your laptop; the agent runs on the server. The token for the server is kept in your system keychain, not in a file.

## Set it up

1. Make sure the server is reachable from this computer, for example through an [SSH tunnel](/networking/ssh-tunnel/).
2. On the server's console, make a one-time code:

   ```text
   agentos devices add laptop --kind device
   ```

3. On your computer, pair with the server and type the code when asked:

   ```text
   agentos remote add http://127.0.0.1:8765
   ```

   Pairing needs a real terminal, because it asks for the code.

## Use it

```text
agentos remote run "say hello"
agentos remote approvals
```

`agentos remote run` sends the task and shows its progress as it streams in. If the agent needs your yes, it tells you to run `agentos remote approvals`, which opens the approval dialog for each waiting request.

## What it may and may not do

- It may start tasks, follow them and answer approvals, because it is a `device` token.
- It may not pair other devices. That needs the server's console.
- Plain `http://` is accepted only for this computer, Tailscale and private network addresses. Any other server must use `https://`.
- The address cannot contain a user name or password.
- If the server stops accepting the token (for example you revoked it), the command tells you to pair again.

<svg viewBox="0 0 600 120" role="img" aria-labelledby="t13" xmlns="http://www.w3.org/2000/svg">
<title id="t13">The remote CLI sends a task with a bearer token and receives a live event stream</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="25" width="190" height="70" rx="8"/>
<rect x="400" y="25" width="190" height="70" rx="8"/>
<path d="M200 50H398"/><path d="M392 45l6 5-6 5"/>
<path d="M400 72H202"/><path d="M208 67l-6 5 6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="105" y="55">Your computer</text><text x="105" y="75" font-size="12">token in the keychain</text>
<text x="495" y="55">Server</text><text x="495" y="75" font-size="12">runs the agent</text>
<text x="300" y="42" font-size="12">task and token</text><text x="300" y="90" font-size="12">live events</text>
</g>
</svg>

## Next

Continue with [MCP and API](/devices/mcp-and-api/).
