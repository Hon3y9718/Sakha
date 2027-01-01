# Web interface

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

**Status: built (WEB 1-24); redesigned 2026-12-24 on branch `web-redesign` (WRD 1-16 in docs/PLAN.md section 18).** The look
is in `DESIGN.md` and `design/mockups/THEMES.md`; this page covers behaviour and security.

## What it is
A browser client of the headless server's API (step 4), served by `agentos serve` itself on the same
address and port. It works against a VPS (over Tailscale or an SSH tunnel) and against AgentOS on
the Mac (`agentos serve` on `http://127.0.0.1:<port>`). It does what the terminal chat does: send a
task, follow it live, cancel it, read the transcript and tool calls, answer approvals, list and
revoke devices, show `/status`, browse past tasks and logs. Everything stays on the server; the
browser holds only its device token, in a cookie its script cannot read.

## Shape
```
src/agentos/web/
  app.py         routes, mounted on agentos.server.app
  render.py      the one render function: string.Template, every value escaped
  guard.py       host check, origin and form-token check, security headers
  session.py     pairing, cookie, sign out, revoke ends the session
  chat.py        send, follow, cancel, transcript
  approvals.py   the two steps and the one-time confirmation
  pages.py       devices, status, history, logs, account
  shell.py       the one page shell: sidebar or rail, top bar, details panel, sheet slot, the device's look
  settings.py    look and assistant settings, saved per device by plain forms
  templates/     one .html file per page, $name placeholders only
  static/        agentos.js (the one script), agentos.css (shared rules), themes.css (eight themes,
                 fonts), vendor/ (fonts, motion, the character), manifest.webmanifest, icons
```
Web routes call the same server functions as the JSON API, with the same token-kind checks, limits
and audit. There is never a second path to a task or an approval.

## Rendering
- Pages are rendered on the server. `render(template, **values)` escapes every value: control and
  bidi characters made visible by `agentos.core.escape` (the terminal's function), then HTML escaping
  with quotes. A rendered fragment is a `NewType` over `str` that only `render` returns, so a list
  of rows can be put into a page without escaping it twice and plain text can never be put in
  unescaped (pyright checks it).
- No markdown rendering and no auto-linking in v1: replies are plain text with preserved line breaks.
- No template engine: a dozen small pages do not need one, and one escape function keeps the
  terminal and the browser identical.

## The script
- One hand-written file, no build step, no runtime npm (CLAUDE.md rule 9). It may use a few well-known allowlisted packages (e.g. Motion for animation) copied into `static/` at a pinned version, with the user's approval each; none on the approvals page, and the CSP stays `'self'` only. Fonts are self-hosted files (e.g. Inter, OFL-1.1), never a CDN. A Python test still checks that our own script never posts.
- Every action works without it through plain forms (POST, then redirect, so a reload never resends).
  The script only opens the task's event stream with `EventSource`, appends events to the transcript
  with `textContent`, and shows a fixed-text notice with a link to the approvals page when an
  approval is asked. It never posts anything.
- A Python test reads its source and fails on any HTML-inserting, code-running or request-making
  API other than reading the stream and the transcript (WEB 9).

## Security headers
`Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self';
connect-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`,
plus `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` (not `no-referrer`: under it browsers send `Origin: null` on form posts, which the origin check must refuse),
`Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`,
`Permissions-Policy: microphone=(), camera=(), geolocation=()`, and `Cache-Control: no-store` on
every page with the user's data.

## Sign-in and forged requests (recommended answers to W1, W2, W6)
- Each browser pairs on its own with `agentos devices add <name> --kind device`; the code is typed
  into the pairing page. A client code is refused.
- The device token goes into a cookie: `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure` over HTTPS,
  lasting until revoked. The cookie works only on web routes; the JSON API takes only the
  `Authorization` header.
- A request whose `Host` is not the listen address is refused (DNS rebinding). Every POST needs the
  cookie, an `Origin` equal to the server's own, and the per-session form token. GET changes nothing.
- Behind a TLS proxy, `[server] public_url = "https://access.example.com"` (a lowercase host name
  only: no path, port, user name, wildcard or IP address) names the address people use. The web
  interface then also accepts exactly that `Host` (never with a port), expects `Origin` to be
  `https://` and that host for a request that came by it, and sets the cookie `Secure`. It trusts
  no `X-Forwarded-*` header: the setting is the only source. The proxy listens outside and
  proxies to the local address; the setting is console-only.
- Revoking ends the session at once; "Sign out" revokes this browser's token on the server.

## Looks and settings (WRD)
- Each device saves its theme (eight names), mode (system, light, dark), layout (sidebar, rail),
  assistant name and character in the device store, through `/settings/theme` and
  `/settings/assistant`: session, same-origin and form token, exact allowed values only (400 and
  nothing saved otherwise), audited as `setting_changed`. Pages read them from the device record,
  never from the request. No image upload: only bundled characters, so no outside picture can sit on
  a page that answers approvals.

## Approvals (invariants 2 and 8)
- Steps one and two are a dialog over the page (no character, no motion). Step one shows the exact action, Refuse first and focused, and "Review to approve". Step two shows
  the action again with Refuse still focused and the default for Enter; Approve needs a click.
- The approve form carries a one-time confirmation issued by step two for that request and device.
- The answer is recorded on the `web` channel with the device name; the first answer from any channel
  wins. Nothing the page receives can answer: the script never posts.

## Install as a window (W5)
A manifest and one icon from the same origin, no service worker, no offline storage. Installing works
from a secure address: `127.0.0.1` on the Mac directly, the VPS through an SSH tunnel; HTTPS through
Tailscale is a later decision.

## Testing
- The real server app with the web mounted, in-process through httpx's ASGI transport, with the
  scripted model, runner fixtures, `FixedClock` and test devices paired through the real route.
- Pages parsed with the standard library's HTML parser to check structure, not matched as text.
- Hypothesis for escaping, the host check and the origin and form-token check.
- With the user's yes (W8), a `browser`-marked suite drives Safari through `safaridriver` over plain
  HTTP, run by hand by the PM.
- Mutation tests on `render`, `guard`, `session` and `approvals`.

## Not in v1
A native Mac app (later: global hotkey, menu-bar icon and system notifications; needs native code and
signing), browser voice (browser speech recognition sends audio to a cloud service, against
invariants 6 and 7), notifications, offline use, pairing or config editing from the browser, HTTPS
and public addresses, Tailscale short names, markdown rendering, more than one user.
