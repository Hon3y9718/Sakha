---
title: "Pair a device"
description: "Connect another computer, a browser or a phone to a running Sakha server with a one-time code."
---

Pairing gives a device its own secret token so it can use your server. You make a one-time code on the server, then type it on the device. The code works once and expires after ten minutes. The server keeps only a hash of the token, so a copy of its files cannot be used to sign in.

## The flow

<svg role="img" viewBox="0 0 440 218" width="100%" style="max-width:440px" xmlns="http://www.w3.org/2000/svg">
<title>Pairing</title>
<defs><marker id="pd" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Server: agentos devices add NAME --kind device</text>
<line x1="220.0" y1="40" x2="220.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#pd)"/>
<rect x="4" y="62" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">One-time code, valid 10 minutes</text>
<line x1="220.0" y1="98" x2="220.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#pd)"/>
<rect x="4" y="120" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Device: agentos remote add URL, type the code</text>
<line x1="220.0" y1="156" x2="220.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#pd)"/>
<rect x="4" y="178" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Token kept on the device, hash on the server</text>
</svg>

## Before you start

- The server is running. Run `agentos serve` on it, and `agentos status` shows where it listens.
- The device can reach that address: the same machine, a private Tailscale address, an SSH tunnel, or an HTTPS address in front of the server. Plain `http` is accepted only for this computer, Tailscale and private networks. See [What listens where](/networking/what-listens-where/).

## Pair a computer with the command line

1. **On the server**, as the user that runs it, make a code:

   ```
   agentos devices add laptop --kind device
   ```

   It prints `pairing code for laptop: ...` and says it works once for 10 minutes.
2. **On the other computer** run:

   ```
   agentos remote add http://100.101.102.103:8765
   ```

   Use your server's address. It asks for the pairing code with hidden typing.
3. It prints `paired as laptop`. The token goes into this computer's keychain only.
4. Test it with `agentos remote run "say hello"`.

## Pair a browser

1. Make a code with `--kind device` as above.
2. Open the server address in the browser. The first page asks for the code.
3. Type it. The browser gets a cookie that the page's script cannot read, and stays signed in until the device is revoked.

## Pair a phone

The Flutter phone app is planned and not built yet. The server side is ready: `agentos pair phone --server http://100.101.102.103:8765` shows a code and a QR code, then waits until the device pairs or the code expires.

## Device or client

`--kind device` is for your own desktop, browser or phone, and it may answer approvals. `--kind client` is for another program such as an MCP client. A client can send tasks but can never approve anything, and each task it sends waits for your yes first.

## See and remove devices

```
agentos devices list
agentos devices revoke laptop
```

Revoking ends that device's access at once. Too many wrong codes or tokens from one address slows it down and then locks it out for 15 minutes. How tokens work is on [Pairing and tokens](/networking/pairing-and-tokens/).

## Next

Continue with [Update the server](/workflows/update-server/).
