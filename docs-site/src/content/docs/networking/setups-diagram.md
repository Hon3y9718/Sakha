---
title: "Setups diagram"
description: "The three ways to reach the server, drawn side by side, with what each one exposes."
---

There are three ways to reach the server. The right one depends on where it runs and where you sit. The server's own port is on a private address in all three.

<svg viewBox="0 0 720 330" role="img" aria-labelledby="t10" xmlns="http://www.w3.org/2000/svg">
<title id="t10">Localhost only, SSH tunnel, and nginx with TLS drawn side by side</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="10" width="220" height="310" rx="10"/>
<rect x="250" y="10" width="220" height="310" rx="10"/>
<rect x="490" y="10" width="220" height="310" rx="10"/>
<rect x="30" y="70" width="180" height="50" rx="8"/><rect x="30" y="200" width="180" height="50" rx="8"/><path d="M120 120V198"/><path d="M115 192l5 6 5-6"/>
<rect x="270" y="70" width="180" height="50" rx="8"/><rect x="270" y="150" width="180" height="40" rx="8" stroke-dasharray="5 4"/><rect x="270" y="230" width="180" height="50" rx="8"/><path d="M360 120V148"/><path d="M360 190V228"/><path d="M355 222l5 6 5-6"/>
<rect x="510" y="70" width="180" height="50" rx="8"/><rect x="510" y="150" width="180" height="40" rx="8"/><rect x="510" y="230" width="180" height="50" rx="8"/><path d="M600 120V148"/><path d="M600 190V228"/><path d="M595 222l5 6 5-6"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="120" y="35" font-weight="bold">Localhost only</text><text x="120" y="52" font-size="12">one machine</text>
<text x="120" y="100">Browser or terminal</text><text x="120" y="228">Sakha 127.0.0.1:8765</text><text x="120" y="290" font-size="12">no network at all</text>
<text x="360" y="35" font-weight="bold">SSH tunnel</text><text x="360" y="52" font-size="12">your machine to a VPS</text>
<text x="360" y="100">Your computer</text><text x="360" y="174" font-size="12">SSH, encrypted</text><text x="360" y="258">Sakha 127.0.0.1:8765</text><text x="360" y="300" font-size="12">only SSH is open</text>
<text x="600" y="35" font-weight="bold">nginx with TLS</text><text x="600" y="52" font-size="12">not yet usable</text>
<text x="600" y="100">Browser</text><text x="600" y="174" font-size="12">nginx, HTTPS</text><text x="600" y="258">Sakha 127.0.0.1:8765</text><text x="600" y="300" font-size="12">80, 443 and SSH open</text>
</g>
</svg>

| Setup | Where it runs | What is open | Good for |
| --- | --- | --- | --- |
| [Localhost](/networking/localhost/) | one machine | nothing | trying it, using it on your Mac |
| [SSH tunnel](/networking/ssh-tunnel/) | a VPS | SSH | one user reaching a VPS today |
| [nginx and TLS](/networking/nginx-tls/) | a VPS | 80, 443, SSH | a browser reaching a name, later |

A private network such as Tailscale is a possible future option. The server already accepts a Tailscale address in `server.listen`, but this documentation does not walk through it.

In every setup, nothing can answer an approval except a paired device of yours. See [Sessions and approvals](/networking/sessions-and-approvals/).

## Next

Continue with [Terminal](/devices/terminal/).
