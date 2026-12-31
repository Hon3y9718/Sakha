---
title: "Forwarded headers"
description: "Why the server ignores headers such as X-Forwarded-For, and what that means behind a proxy."
---

When a proxy forwards a request, it often adds headers that say where the request really came from, such as `X-Forwarded-For`, `X-Forwarded-Proto` and `X-Real-IP`. Sakha does not trust any of them.

## Why not

Anyone who can reach the server can type those headers. If the server believed `X-Forwarded-For`, an attacker could write any address there. That would let them:

- dodge the limit on failed pairing attempts, which counts failures per address;
- pretend to come from a trusted address in the log;
- claim a request was HTTPS when it was not.

Sakha takes the address from the real network connection and the scheme from the way it was reached. The server runs with its proxy-header support turned off (`proxy_headers=False`), and the web guard reads only the `Host` header and the connection's address.

<svg viewBox="0 0 640 150" role="img" aria-labelledby="t9" xmlns="http://www.w3.org/2000/svg">
<title id="t9">A forged X-Forwarded-For header is ignored; the server uses the connection address</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="40" width="170" height="70" rx="8"/>
<rect x="260" y="40" width="160" height="70" rx="8"/>
<rect x="490" y="40" width="140" height="70" rx="8"/>
<path d="M180 75H258"/><path d="M252 70l6 5-6 5"/>
<path d="M420 75H488"/><path d="M482 70l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="95" y="70">Request with</text><text x="95" y="90" font-size="12">X-Forwarded-For: 1.2.3.4</text>
<text x="340" y="70">Server</text><text x="340" y="90" font-size="12">ignores the header</text>
<text x="560" y="70">Limiter uses</text><text x="560" y="90" font-size="12">the real address</text>
</g>
</svg>

## What it means behind a proxy

Behind nginx every request seems to come from `127.0.0.1`, the proxy. The failed-attempt limit then counts all users as one address. That is why the proxy applies its own per-address rate limits for pairing and sign-in. The rules for naming the public address are explicit, not guessed from headers.

:::note[Arrives with v0.0.1]
The setting `server.public_url` tells the server its one public `https://` name. It is the explicit replacement for trusting forwarded headers: the server still ignores `X-Forwarded-*`, and uses that name for the host check, the origin check and the `Secure` cookie.
:::

## Next

Continue with [Setups diagram](/networking/setups-diagram/).
