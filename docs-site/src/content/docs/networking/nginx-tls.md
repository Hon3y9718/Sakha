---
title: "nginx and TLS"
description: "Put a web server with HTTPS in front of Sakha so a browser can reach it by name. Most of this arrives with the next release."
---

TLS is the encryption behind `https://`. A reverse proxy such as nginx sits in front of Sakha, holds the certificate, talks HTTPS to the world and forwards plain requests to Sakha on the same machine. Sakha itself never listens publicly and never terminates TLS.

## Where this stands

Today the server accepts only requests whose `Host` is its own listen address and port, for example `127.0.0.1:8765`. A proxy sends the public name (for example `Host: your-name.example.com`), so the server answers `421` to it. There is no setting on `main` that lets the server accept a public name. For now use [localhost](/networking/localhost/) or an [SSH tunnel](/networking/ssh-tunnel/).

<svg viewBox="0 0 700 150" role="img" aria-labelledby="t4" xmlns="http://www.w3.org/2000/svg">
<title id="t4">A browser reaches nginx over HTTPS; nginx forwards to Sakha on 127.0.0.1:8765</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="40" width="130" height="70" rx="10"/>
<rect x="260" y="40" width="150" height="70" rx="10"/>
<rect x="530" y="40" width="150" height="70" rx="10"/>
<path d="M140 75H258"/><path d="M252 70l6 5-6 5"/>
<path d="M410 75H528"/><path d="M522 70l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="75" y="80">Browser</text>
<text x="335" y="70">nginx</text><text x="335" y="90" font-size="12">ports 80 and 443</text>
<text x="605" y="70">Sakha</text><text x="605" y="90" font-size="12">127.0.0.1:8765</text>
<text x="199" y="65" font-size="12">HTTPS</text><text x="469" y="65" font-size="12">plain HTTP</text>
</g>
</svg>

Port 8765 stays on `127.0.0.1`. Only nginx listens on the internet. Never open 8765 in a firewall.

:::note[Arrives with v0.0.1]
A new server setting, `server.public_url`, names the one public `https://` address Sakha should accept. It is set from the server's console only, never from a device or the chat. With it, the host check accepts exactly that name, the pairing and approval forms expect that origin, and the session cookie is marked `Secure`. The repo ships a ready nginx site file (`docs/deploy/nginx-access.conf`) and a shared snippet (`docs/deploy/nginx-sakha-proxy.conf`) for it.

The steps will be:

1. Point a DNS A record for your name at the server.
2. Put the shared snippet at `/etc/nginx/snippets/sakha-proxy.conf` and the site file in nginx's sites folder, with your name in `server_name`.
3. Get a certificate for the name with certbot.
4. Set `server.public_url` to `https://` plus your name, and restart the server.
5. Pair a browser with a one-time code, as for any device.

The snippet forwards to `http://127.0.0.1:8765`, passes the `Host` header on, turns buffering off so live task output streams, and allows long waits for approvals. The site file redirects port 80 to HTTPS, limits pairing and sign-in attempts to ten a minute per address, allows request bodies of 1 MB only, and sends a `Strict-Transport-Security` header.
:::

## Why this design

- TLS and rate limits belong in a tool made for them. Sakha stays small and listens only on a private address.
- The server does not guess its public name from request headers. See [Forwarded headers](/networking/forwarded-headers/).
- Pairing and approvals stay the same behind the proxy. A proxy can never answer an approval; only a paired device can.

## Next

Continue with [Pairing and tokens](/networking/pairing-and-tokens/).
