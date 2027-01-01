---
title: "Phone"
description: "The planned phone app: what it will do, how it will pair, and what stays on the server."
---

The phone app is planned. There is no app to install today, and the `mobile/` folder does not exist on `main` yet. This page describes what the design says it will be, so you know what to expect.

## What it will be

A small client of your own Sakha server, for iOS and Android, built with Flutter. It will start tasks, follow them live, cancel them and answer approvals. All thinking, tools, keys and the audit log stay on the server. The phone is one more place where you can say yes or no.

## What exists today

The server side of pairing a phone is there:

```text
agentos pair phone --server http://100.101.102.103:8765
```

`agentos pair` shows a code and a QR code, then waits until the phone has paired. The address in the example is a private (Tailscale-style) address. The approval route already accepts the channel `phone`, so an answer from the phone is recorded as one.

## What it may and may not do

- It holds only its own device token, kept in the phone's secure storage. It never holds a model key or any other server secret.
- It will be a `device`, so it can answer approvals. The first answer from any channel wins.
- It starts a task only when you send one. Nothing on the phone schedules work.
- Speech to text will run on the phone and only text will leave it. There is no wake word on the phone in the first version.
- It escapes every text it shows, because task text can contain anything.

<svg viewBox="0 0 560 120" role="img" aria-labelledby="t15" xmlns="http://www.w3.org/2000/svg">
<title id="t15">The planned phone app talks to the server with a device token</title>
<g fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4">
<rect x="10" y="25" width="190" height="70" rx="8"/>
</g>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="360" y="25" width="190" height="70" rx="8"/>
<path d="M200 60H358"/><path d="M352 55l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="105" y="55">Phone app</text><text x="105" y="75" font-size="12">planned</text>
<text x="455" y="55">Server</text><text x="455" y="75" font-size="12">holds all the work</text>
<text x="280" y="52" font-size="12">tasks, approvals</text>
</g>
</svg>

## Next

Continue with [Approve a risky action](/workflows/approve-risky-action/).
