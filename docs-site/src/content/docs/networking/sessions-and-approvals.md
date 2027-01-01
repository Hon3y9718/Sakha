---
title: "Sessions and approvals"
description: "How a browser stays signed in, and why only a paired device of yours can say yes to a risky action."
---

A session is how the browser remembers it is paired. Approvals are the yes-or-no questions the server asks before a risky action, such as sending an email. This page covers both, because they share one rule: only you can answer.

## The browser session

When you pair a browser, the server sets one cookie that holds the device token. The cookie is:

- `HttpOnly`: the page's script cannot read it;
- `SameSite=Strict`: another site cannot make the browser send it;
- `Secure` when the page is served over HTTPS;
- kept until you revoke the device or sign out (browsers keep it for at most about 400 days).

The cookie works only on the web pages. The JSON API accepts only a token in an `Authorization` header, never a cookie. Signing out revokes this browser's token on the server, and revoking a device from anywhere ends its session at once.

## Who may answer an approval

Every risky action waits for an answer. The rule has no exceptions:

- Only a paired `device` token can list or answer approvals. A `client` token (another program, such as an agent over MCP) gets a refusal.
- The answer is recorded with the channel it came on and the device name.
- The first answer from any channel wins. A later answer is refused and says which channel answered.
- A task a client starts is itself held until you approve it, so a client cannot start work on its own.

<svg viewBox="0 0 700 170" role="img" aria-labelledby="t6" xmlns="http://www.w3.org/2000/svg">
<title id="t6">A client starts a task, the server asks the user's device, only the device's answer counts</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="20" width="150" height="50" rx="8"/>
<rect x="270" y="20" width="160" height="50" rx="8"/>
<rect x="270" y="100" width="160" height="50" rx="8"/>
<rect x="540" y="100" width="150" height="50" rx="8"/>
<path d="M160 45H268"/><path d="M262 40l6 5-6 5"/>
<path d="M350 70V98"/><path d="M345 92l5 6 5-6"/>
<path d="M538 125H432"/><path d="M438 120l-6 5 6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="85" y="50">Client program</text>
<text x="350" y="50">Server</text>
<text x="350" y="130">Approval waits</text>
<text x="615" y="130">Your device</text>
<text x="85" y="95" font-size="12">no route to answer</text>
</g>
</svg>

## The web's two steps

The browser asks twice before it accepts a yes:

1. The first dialog shows the exact action. Refuse is focused first. You choose "Review to approve".
2. The second dialog shows the action again. Approve needs a deliberate click.

The approve form carries a one-time confirmation made by step two for that request and device. An approve sent without it is refused. The page's script never posts anything, so nothing the page receives can answer for you.

## Forged requests

Every POST from the browser must carry the session cookie, an `Origin` equal to the server's own, and a form token made from the session. A request from another site fails one of these. See [Host and origin checks](/networking/host-and-origin-checks/).

## Next

Continue with [Host and origin checks](/networking/host-and-origin-checks/).
