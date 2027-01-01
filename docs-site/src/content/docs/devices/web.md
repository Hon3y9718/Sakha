---
title: "Web"
description: "The browser interface served by the server: what it shows, how you sign in, and what it will not do."
---

The browser interface is a set of pages served by `agentos serve` on the same address and port as the API. You pair a browser once, then send tasks, follow them live and answer approvals from a tab.

## Open it

1. Start the server and reach it by [localhost](/networking/localhost/) or an [SSH tunnel](/networking/ssh-tunnel/).
2. Open `http://127.0.0.1:8765`.
3. Make a code with `agentos devices add browser --kind device` and type it into the pairing page.

## What you can do

- Send a task and follow it live: the transcript and tool calls appear as they happen.
- Cancel a task.
- Answer approvals in two steps (see [Sessions and approvals](/networking/sessions-and-approvals/)).
- List paired devices and revoke one.
- Read the status page, past tasks and logs.
- Choose a look for this browser: theme, light or dark mode, layout, and the assistant's name and character.
- Sign out, which revokes this browser's token.

## What it will not do

- It cannot pair other devices or change server settings. Pairing needs the console.
- It cannot approve by script. The page's one script only opens the live stream and shows a notice. It never posts.
- It does not render markdown or auto-link text. Replies are plain text, which closes a way to hide a fake button in a reply.
- It has no browser voice. Speech recognition in browsers sends audio to a cloud service, against the rule that audio stays on your device.
- It does not accept pictures. Only bundled characters, so no outside image can sit on a page that answers approvals.

## How it is protected

- Pages are rendered on the server and every value is escaped.
- The content policy allows only the server's own files.
- A page cannot be framed by another site.
- Every form post passes the [Host and origin checks](/networking/host-and-origin-checks/).
- The cookie is `HttpOnly` and `SameSite=Strict`.

<svg viewBox="0 0 560 120" role="img" aria-labelledby="t12" xmlns="http://www.w3.org/2000/svg">
<title id="t12">The browser holds a cookie and uses forms; the server holds everything else</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="25" width="200" height="70" rx="8"/>
<rect x="340" y="25" width="210" height="70" rx="8"/>
<path d="M210 50H338"/><path d="M332 45l6 5-6 5"/>
<path d="M340 72H212"/><path d="M218 67l-6 5 6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="110" y="55">Browser</text><text x="110" y="75" font-size="12">cookie only</text>
<text x="445" y="55">Server</text><text x="445" y="75" font-size="12">tasks, keys, audit log</text>
<text x="275" y="42" font-size="12">forms</text><text x="275" y="90" font-size="12">pages</text>
</g>
</svg>

## Next

Continue with [Remote CLI](/devices/remote-cli/).
