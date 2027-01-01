---
title: "Ports table"
description: "A quick reference of every port Sakha uses, who opens it and whether it may be reachable from outside."
---

This is the short reference. Sakha itself opens one port. If you add a web server in front, that web server opens the public ones.

| Port | Opened by | Bound to | Reachable from outside? |
| --- | --- | --- | --- |
| 8765 (default, `server.port`) | `agentos serve` | `127.0.0.1` (default, `server.listen`) | Never. Not directly, not through a firewall rule. |
| 80 and 443 | nginx or another proxy you add | all addresses | Yes, by design. Only if you set up a proxy. |
| 22 | SSH on the server | all addresses | Yes. It is how you reach the server and make a tunnel. |

## Port 8765 is never exposed

The default port is 8765 and the default address is `127.0.0.1`. Do not open this port in a cloud firewall, a security group or a router. Three things back this up:

- The server refuses to start on a public address, on `0.0.0.0`, on `::` or on a host name. Only loopback, Tailscale and private network ranges are accepted.
- The server checks the `Host` header and refuses a name it does not expect, so reaching the port by another route does not work.
- Even a request that reaches the port still needs a valid token.

The port number can be changed with `server.port` (1024 to 65535). The address is set with `server.listen`, which only the console can change, not a device or the chat.

<svg viewBox="0 0 640 170" role="img" aria-labelledby="t8" xmlns="http://www.w3.org/2000/svg">
<title id="t8">The internet reaches only the proxy and SSH; port 8765 sits behind them on loopback</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="20" width="130" height="130" rx="10"/>
<rect x="200" y="20" width="200" height="130" rx="10" stroke-dasharray="5 4"/>
<rect x="440" y="55" width="190" height="60" rx="8"/>
<path d="M140 50H230"/><path d="M224 45l6 5-6 5"/>
<path d="M140 110H230"/><path d="M224 105l6 5-6 5"/>
<path d="M400 85H438"/><path d="M432 80l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="75" y="90">Internet</text>
<text x="300" y="45" font-size="12">server machine</text>
<text x="300" y="75">80, 443 (proxy)</text><text x="300" y="125">22 (SSH)</text>
<text x="535" y="80">127.0.0.1:8765</text><text x="535" y="98" font-size="12">Sakha only</text>
</g>
</svg>

## Next

Continue with [Forwarded headers](/networking/forwarded-headers/).
