---
title: "Localhost"
description: "The simplest setup: the server and every client run on one machine and nothing leaves it."
---

Localhost means "this same computer". In this setup the server and the client live on one machine, for example your Mac. Nothing crosses a network, so there is nothing to protect on the wire.

## When to use it

- You run Sakha on your Mac and use it from the terminal or a browser tab on that Mac.
- You want to try the browser interface before setting up a server.

## Steps

1. Start the server in the background:

   ```text
   agentos serve
   ```

2. Check where it listens:

   ```text
   agentos status
   ```

3. Open `http://127.0.0.1:8765` in your browser.
4. Make a one-time pairing code and type it into the page:

   ```text
   agentos devices add mac --kind device
   ```

5. Stop the server when you are done:

   ```text
   agentos stop
   ```

`agentos serve --logs` shows the server's log and `agentos serve --foreground` runs it in the terminal instead.

<svg viewBox="0 0 560 140" role="img" aria-labelledby="t2" xmlns="http://www.w3.org/2000/svg">
<title id="t2">Browser and terminal on the same machine talk to the server on 127.0.0.1</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="10" width="540" height="120" rx="12" stroke-dasharray="5 4"/>
<rect x="30" y="35" width="130" height="60" rx="8"/>
<rect x="390" y="35" width="140" height="60" rx="8"/>
<path d="M160 65H388"/><path d="M382 60l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="95" y="60">Browser or</text><text x="95" y="78">terminal</text>
<text x="460" y="60">Server</text><text x="460" y="78">127.0.0.1:8765</text>
<text x="275" y="55" font-size="12">plain HTTP, same machine</text>
<text x="275" y="122" font-size="12">your computer</text>
</g>
</svg>

## Things to know

- Plain HTTP is fine here. The traffic never leaves the machine, so there is no need for a certificate.
- The browser must use the address the server listens on. The server answers `127.0.0.1:8765` and `localhost:8765` when it listens on `127.0.0.1`. See [Host and origin checks](/networking/host-and-origin-checks/).
- To use a different port, change `server.port` (see `agentos config set`).

## Next

Continue with [SSH tunnel](/networking/ssh-tunnel/).
