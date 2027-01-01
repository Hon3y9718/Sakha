---
title: "Pair a phone"
description: "The phone app is planned and not built yet. Use the web page on your phone today."
---

The Flutter phone app is planned, and it does not exist yet: there is nothing to install on a phone today. It is meant to be a thin client of your own Sakha server. It would start tasks, follow them, cancel them and answer approvals, while the models, tools, keys and the audit log stay on the server.

What you can do now is open the [web page](/usage/web-page/) in your phone's browser. It does the same jobs, including answering approvals. This recipe shows how to pair a phone's browser.

## What you need

- A running server that the phone can reach. The server only listens on a private address, so use a private network (for example a VPN between your devices) or an SSH tunnel. See [Setups diagram](/networking/setups-diagram/).
- The server's address as the phone sees it.

## 1. Make the server reachable by the phone

By default the server listens on `127.0.0.1`, which only the same machine can reach. To use a private-network address, set it by hand in the config file on the server, because `server.listen` is a console-only setting that no device may change. Then restart:

```
agentos stop
agentos serve
```

A public address is refused. Only loopback and private-network addresses are accepted. See [What listens where](/networking/what-listens-where/).

## 2. Make a pairing code

```
agentos pair phone --server http://100.101.102.103:8765
```

Use your own server address in place of the example one. The command prints a one-time pairing code, says how long it works, and waits until the device pairs. With `--server` it also draws a QR code that holds the address and the code. Press Ctrl+C to stop waiting; the code still works until it expires.

The same code can be made without the waiting and the QR code:

```
agentos devices add phone --kind device
```

## 3. Pair the browser

Open the server address on the phone, and type the code on the pairing page. The phone becomes a device named `phone`. You can now send tasks, follow them and answer approvals from it.

The QR code is meant for the planned phone app. The web page asks you to type the code.

## 4. Check and remove

```
agentos devices list
agentos devices revoke phone
```

Revoking ends the session at once. Do this if the phone is lost.

:::note[Arrives with v0.0.1]
A public HTTPS address for reaching your server without a tunnel is planned, but it is not part of the current build. Until then use a private network or an SSH tunnel.
:::

## Next

Continue with [Update](/operations/update/).
