---
title: "Choose your setup"
description: "A short set of questions that lands you on one of three layouts, with the install pages to read for each."
---

Sakha can run on your own computer, on a server, or on both. This page asks a few questions and tells you which pages to read. If you only want to try it, pick "Mac only" and ignore the rest.

## The three layouts

<svg viewBox="0 0 640 250" role="img" xmlns="http://www.w3.org/2000/svg" style="max-width:100%;height:auto" fill="none" stroke="currentColor" stroke-width="1.5" font-family="sans-serif" font-size="13">
  <title>Three layouts: Mac only, Mac plus VPS, VPS plus phone</title>
  <rect x="10" y="10" width="190" height="70" rx="6"/>
  <text x="105" y="40" text-anchor="middle" fill="currentColor" stroke="none">Mac only</text>
  <text x="105" y="60" text-anchor="middle" fill="currentColor" stroke="none">chat + server on the Mac</text>
  <rect x="225" y="10" width="190" height="70" rx="6"/>
  <text x="320" y="40" text-anchor="middle" fill="currentColor" stroke="none">Mac plus VPS</text>
  <text x="320" y="60" text-anchor="middle" fill="currentColor" stroke="none">Mac is a client of the VPS</text>
  <rect x="440" y="10" width="190" height="70" rx="6"/>
  <text x="535" y="40" text-anchor="middle" fill="currentColor" stroke="none">VPS plus phone</text>
  <text x="535" y="60" text-anchor="middle" fill="currentColor" stroke="none">phone app: planned</text>
  <rect x="225" y="130" width="90" height="50" rx="6"/>
  <text x="270" y="160" text-anchor="middle" fill="currentColor" stroke="none">Your Mac</text>
  <rect x="385" y="130" width="120" height="50" rx="6"/>
  <text x="445" y="160" text-anchor="middle" fill="currentColor" stroke="none">VPS (headless)</text>
  <line x1="315" y1="155" x2="385" y2="155"/>
  <polyline points="377,150 385,155 377,160"/>
  <text x="350" y="205" text-anchor="middle" fill="currentColor" stroke="none">private network or tunnel</text>
</svg>

| Layout | Pick it when | Read |
|---|---|---|
| Mac only | You want to try Sakha, or you only work on one computer. | [Install on a Mac](/get-started/install-mac/) |
| Mac plus VPS | You want tasks and standing orders to keep running when your Mac is closed. | Both install pages, then [Connect a client](/get-started/connect-a-client/) |
| VPS plus phone | You want to approve actions from your phone. The phone app does not exist yet. | [Install on a VPS](/get-started/install-vps/), then [Phone](/devices/phone/) |

## Questions to ask yourself

1. Does it need to run while your computer is off? If yes, you need a server (a VPS, a rented Linux machine). If no, stay on the Mac.
2. Do you want it to use your Mac's own apps and files? That is the local mode. A VPS has no screen, so it cannot.
3. Who else will reach the server? Sakha is single-user. The server only listens on this machine, a Tailscale address or a private network address; a public address is refused. To use it from outside you put a web server with TLS in front, or use a tunnel. See [nginx and TLS](/networking/nginx-tls/) and [SSH tunnel](/networking/ssh-tunnel/).

## Install route

On a Mac or any Linux machine you install the `agentos` command from a package channel. On a VPS you can also install from a checkout of the code and run it under systemd, which is the route the hosting runbooks describe.

:::note[Arrives with v0.0.1]
A Docker install of the headless server is planned, so you will be able to pick Docker or a plain host install. Today only the host install exists.
:::

## Which clients you can use

| Client | Works with | Page |
|---|---|---|
| Terminal chat | Local, or any server you paired with | [Terminal](/devices/terminal/) |
| Web page | The server's own address | [Web](/devices/web/) |
| Remote command line | A paired server | [Remote CLI](/devices/remote-cli/) |
| MCP clients (such as Claude Code) | Over stdio, through `agentos mcp` | [MCP and API](/devices/mcp-and-api/) |
| Phone | Planned | [Phone](/devices/phone/) |

## Next

Continue with [Quickstart](/start-here/quickstart/).
