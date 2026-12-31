---
title: "Host and origin checks"
description: "The two checks that stop other websites from talking to your local server through your browser."
---

A browser on your computer can be tricked by a web page into sending requests to a server that lives only on your machine. Sakha blocks this with two checks: one on the `Host` header, one on the `Origin` header of every form post.

## The Host check

Every request carries a `Host` header with the address the browser typed. The server accepts a request only when its `Host` equals the address and port it listens on. When it listens on a loopback address it also accepts `localhost` with the same port.

| Server listens on | Accepted `Host` |
| --- | --- |
| `127.0.0.1:8765` | `127.0.0.1:8765`, `localhost:8765` |
| a private address, such as a Tailscale one | that address and port only |

Anything else gets `421` and an entry in the log. Exactly one `Host` header is allowed.

This stops DNS rebinding. In that attack a hostile site points its own name at `127.0.0.1` after you load it, so your browser would send it to your server. The hostile site's name would arrive in `Host`, and the server would refuse it.

<svg viewBox="0 0 640 150" role="img" aria-labelledby="t7" xmlns="http://www.w3.org/2000/svg">
<title id="t7">The Host check passes the expected address and refuses another name with 421</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="20" width="170" height="40" rx="8"/>
<rect x="10" y="90" width="170" height="40" rx="8"/>
<rect x="270" y="45" width="130" height="60" rx="8"/>
<rect x="490" y="20" width="140" height="40" rx="8"/>
<rect x="490" y="90" width="140" height="40" rx="8"/>
<path d="M180 40L268 65"/><path d="M180 110L268 85"/>
<path d="M400 62L488 40"/><path d="M400 88L488 110"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="95" y="45">Host: 127.0.0.1:8765</text>
<text x="95" y="115">Host: evil.example</text>
<text x="335" y="80">Host check</text>
<text x="560" y="45">served</text><text x="560" y="115">421 refused</text>
</g>
</svg>

## The Origin and form-token check

Every POST to the web pages must pass these tests:

1. The `Origin` header must equal the server's own origin (its scheme and `Host`). A form posted from another site has a different origin and gets `403`.
2. The form must carry a token made from the session cookie. A request without the right token gets `403`.
3. The session cookie must belong to a paired `device`.

A GET never changes anything, so a link on another site cannot cause an action. The `Referrer-Policy` is `same-origin` and not `no-referrer`, because with `no-referrer` browsers send `Origin: null` on form posts and the check would have to refuse every one.

## Other protections on every page

The server adds these security headers to every response: a strict content policy that allows only its own files, `X-Frame-Options: DENY` so no site can frame the page, `nosniff`, and a permissions policy that turns off the microphone, camera and location. Pages with your data are marked `no-store`.

## Next

Continue with [Ports table](/networking/ports-table/).
