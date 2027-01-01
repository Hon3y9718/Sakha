---
title: "The web page"
description: "Start the server, pair your browser and use Sakha from a web page."
---

Sakha can also be used from a web page. The page is served by Sakha's own server, so there is nothing else to install. It does what the terminal chat does: send a task, follow it live, cancel it, read what it did and answer approvals. Everything stays on the machine that runs the server. Your browser keeps only a sign-in cookie.

## Start the server

```
agentos serve
```

This starts the server in the background. It prints where it runs and how to stop it. By default it listens on `127.0.0.1` (this machine only), port 8765. Other commands:

```
agentos status
agentos serve --logs
agentos stop
```

`agentos status` says whether the server runs and where. `agentos serve --logs` shows its log. `agentos serve --foreground` runs it in the current window instead of the background.

## Pair your browser

A browser signs in once with a one-time code.

1. Make a code: `agentos devices add laptop --kind device`. It prints a pairing code that works once and expires after a few minutes.
2. Open the server address in the browser, for example `http://127.0.0.1:8765`.
3. Type the code into the pairing page.

The code belongs to a device name you choose. A code made with `--kind client` is for programs and is refused by the web page. See [Pairing and tokens](/networking/pairing-and-tokens/).

To list or stop devices:

```
agentos devices list
agentos devices revoke laptop
```

Revoking a device ends its session at once. The page's "Sign out" does the same for this browser.

## What you can do

- Send a task and watch the steps arrive live.
- Cancel a running task.
- Read past tasks, the log and the transcript with its tool calls.
- Answer approvals in two steps (see [Approvals](/usage/approvals/)).
- See the server's status and the list of paired devices, and revoke one.
- Choose a look for this device: a theme, light or dark mode, and a layout.

Replies are plain text. The page has no voice and no push notifications.

## Safety of the page

The page is built so a web page cannot approve for you. Its one script never posts anything. Every change is a plain form, checked against the page's own address and a per-session token. The browser refuses to run anything not served by Sakha. More in [Host and origin checks](/networking/host-and-origin-checks/) and [Sessions and approvals](/networking/sessions-and-approvals/).

## Reaching it from elsewhere

The server only listens on a private address (this machine or a private network). To use it from a phone or another computer, use a private network or an SSH tunnel; see [Setups diagram](/networking/setups-diagram/).

:::note[Arrives with v0.0.1]
A public address that reaches your server over HTTPS, and changing settings from the web page, are planned but not part of the current build.
:::

## Next

Continue with [Approvals](/usage/approvals/).
