---
title: "Pairing and tokens"
description: "How a computer, browser or program becomes trusted by the server, and what the token it receives can do."
---

Pairing is how the server learns to trust a device. You ask the server for a one-time code, type the code on the new device, and the device receives a long secret called a token. From then on the device sends that token with every request.

## Two kinds of token

| Kind | For | Can answer approvals | Command |
| --- | --- | --- | --- |
| `device` | you: your computer, browser, phone | yes | `agentos devices add NAME --kind device` |
| `client` | another program, such as an agent over MCP | never | `agentos devices add NAME --kind client` |

A device is a place where you sit. A client is a program that acts for you. Keeping them apart is how Sakha keeps the rule that no caller can approve its own or anyone's requests.

## The steps

<svg viewBox="0 0 680 150" role="img" aria-labelledby="t5" xmlns="http://www.w3.org/2000/svg">
<title id="t5">Pairing: the server console makes a code, the new device sends it, the server returns a token</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="170" height="80" rx="10"/>
<rect x="500" y="30" width="170" height="80" rx="10"/>
<path d="M180 55H498"/><path d="M492 50l6 5-6 5"/>
<path d="M498 90H182"/><path d="M188 85l-6 5 6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="95" y="65">New device</text><text x="95" y="85" font-size="12">types the code</text>
<text x="585" y="65">Server</text><text x="585" y="85" font-size="12">keeps a hash only</text>
<text x="340" y="48" font-size="12">1. one-time code</text>
<text x="340" y="112" font-size="12">2. token, shown once</text>
</g>
</svg>

1. On the server's console, run `agentos devices add laptop --kind device`. It prints a one-time code.
2. On the new computer, run `agentos remote add http://127.0.0.1:8765` (or your server's address) and type the code. In a browser, type the code into the pairing page.
3. The server checks the code and replies with a token, once. The terminal client keeps it in the system keychain. A browser keeps it in a cookie.

`agentos devices list` shows paired devices. `agentos devices revoke laptop` stops one at once.

## Limits that protect you

- A code is 8 characters, works once, and is valid for 10 minutes.
- The server stores only a hash (a one-way fingerprint) of each code and token, never the secret itself.
- Ten wrong codes or tokens from one address within ten minutes lock that address out for fifteen minutes. Earlier failures are slowed down first.
- Pairing, signing out and revoking are written to the audit log with the device name.
- A code made for a client cannot be used to sign in a browser, and a client token cannot be used on the web pages.

## What a token can do

The token proves who is calling. It does not grant more than its kind allows: a `device` can start tasks, follow them and answer approvals; a `client` can start tasks that wait for your yes, and see only its own. See [Sessions and approvals](/networking/sessions-and-approvals/) and [MCP and API](/devices/mcp-and-api/).

## Next

Continue with [Sessions and approvals](/networking/sessions-and-approvals/).
