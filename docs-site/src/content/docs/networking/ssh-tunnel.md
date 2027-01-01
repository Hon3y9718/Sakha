---
title: "SSH tunnel"
description: "Reach a server on a remote machine by forwarding its local port to yours over SSH."
---

An SSH tunnel is a private pipe from your computer to a remote one. The server stays on `127.0.0.1` on the remote machine, with no open port, and SSH carries your traffic to it. For a single user this is the simplest safe way to reach a VPS.

## How it works

The `-L` option of `ssh` makes your own computer listen on a port and send everything that arrives there through the SSH connection to a port on the server machine.

<svg viewBox="0 0 640 150" role="img" aria-labelledby="t3" xmlns="http://www.w3.org/2000/svg">
<title id="t3">Your computer's port 8765 is forwarded over SSH to the server's 127.0.0.1:8765</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="190" height="90" rx="10"/>
<rect x="440" y="30" width="190" height="90" rx="10"/>
<path d="M200 75H438" stroke-width="3"/><path d="M432 69l6 6-6 6"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="105" y="62">Your computer</text><text x="105" y="82">127.0.0.1:8765</text><text x="105" y="102" font-size="12">browser, remote CLI</text>
<text x="535" y="62">Server machine</text><text x="535" y="82">127.0.0.1:8765</text><text x="535" y="102" font-size="12">agentos serve</text>
<text x="320" y="62" font-size="12">encrypted by SSH</text><text x="320" y="100" font-size="12">no public port</text>
</g>
</svg>

## Steps

1. On the server machine, start Sakha and leave it listening on the default `127.0.0.1:8765`:

   ```text
   agentos serve
   ```

2. On the server, make a one-time code for your computer:

   ```text
   agentos devices add laptop --kind device
   ```

3. On your computer, open the tunnel. Use the same port number on both sides:

   ```text
   ssh -L 8765:127.0.0.1:8765 you@your-server
   ```

4. Leave that terminal open. In another one, pair and use the server:

   ```text
   agentos remote add http://127.0.0.1:8765
   agentos remote run "say hello"
   ```

   `agentos remote add` asks you to type the code from step 2.

5. For the browser interface, open `http://127.0.0.1:8765` and type the same kind of code into the page.

## Why the same port on both sides

The server only answers requests whose `Host` is its own address and port. The browser sends the address you typed. If you forwarded local port 9000 and opened `127.0.0.1:9000`, the server would refuse it because it listens on 8765. Keep both sides at the same number. If you changed `server.port`, use that number. See [Host and origin checks](/networking/host-and-origin-checks/).

## Good to know

- The tunnel lives only while the `ssh` command runs. Close it and access ends.
- Plain `http://127.0.0.1` is accepted by `agentos remote add` because the address is on your own computer.
- Signing in to Google on a server works the same way: the sign-in page returns to a `127.0.0.1` address on the server, so forward that port too.

## Next

Continue with [nginx and TLS](/networking/nginx-tls/).
