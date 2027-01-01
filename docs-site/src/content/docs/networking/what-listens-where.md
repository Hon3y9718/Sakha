---
title: "What listens where"
description: "Which programs open a network port, who may reach them, and why the answer is almost always only this machine."
---

Sakha opens one network port, and only when you start its server. The server listens on one address, which is your own machine or a private network, and never on the open internet. Everything else in this section is about how your devices reach that one port safely.

## The one listener

`agentos serve` starts the background server. It listens on the address in `server.listen` and the port in `server.port`. The defaults are `127.0.0.1` and `8765`. The address `127.0.0.1` means "this machine only": no other computer can connect to it.

The same port serves two things:

- the JSON API that the terminal client, other agents and the phone use;
- the browser interface (the web pages).

There is no second port and no separate web server.

<svg viewBox="0 0 640 170" role="img" aria-labelledby="t1" xmlns="http://www.w3.org/2000/svg">
<title id="t1">One server listens on one local port; clients on the same machine reach it directly</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="20" width="190" height="130" rx="10"/>
<rect x="260" y="50" width="200" height="70" rx="10"/>
<path d="M200 85H258"/><path d="M252 80l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="105" y="42">Clients on this machine</text>
<text x="105" y="88">terminal, browser,</text><text x="105" y="106">other agents</text>
<text x="360" y="82" font-weight="bold">agentos serve</text>
<text x="360" y="102">127.0.0.1:8765</text>
<text x="520" y="90" font-size="12">nothing else opens</text><text x="520" y="106" font-size="12">a port</text>
</g>
</svg>

## What does not listen

- The shell sandbox runner is started by the server and talked to over a pipe. It opens no port.
- The terminal chat (`agentos`) runs the agent inside its own process. It opens no port.
- `agentos remote`, `agentos mcp` and the phone are clients. They connect out to the server and open no port.

## Why only private addresses

The server refuses to start on a public address, on `0.0.0.0`, on `::` or on a host name. It accepts only these ranges:

| Range | What it is |
| --- | --- |
| `127.0.0.0/8` and `::1` | this machine |
| `100.64.0.0/10` | a Tailscale private network |
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | private networks |
| `fc00::/7` | private IPv6 |

The reason is simple: the API can start tasks. It must never be reachable from the internet without a layer in front that you control.

## Next

Continue with [Localhost](/networking/localhost/).
