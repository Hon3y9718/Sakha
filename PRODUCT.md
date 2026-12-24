# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
One person, the owner of the AgentOS server, on a phone or laptop browser. Moments: sending a task, watching it run, answering an approval, checking devices and past tasks. Single-user in v1; multi-user is a v2 possibility only.

## Product Purpose
A browser client of the headless AgentOS server (served by `agentos serve`), doing what the terminal chat does: send a task, follow it live, cancel it, read the transcript and tool calls, answer approvals, list and revoke devices, show status, browse history. Success: the owner can safely see and control their assistant from anywhere without a native app.

## Positioning
Approvals are the product's core promise: risky actions always need the owner, in two deliberate steps, and nothing the page receives can answer one.

## Operating Context
Reached over Tailscale, an SSH tunnel, or localhost. Pairs each browser with a device code. Often used on a phone, for short checks and quick decisions.

## Capabilities and Constraints
Server-rendered pages. One hand-written script (event stream only, never posts), no npm, no build step, no library. Every action works through plain forms without the script. Strict CSP: self-hosted styles and script only, no inline code. Plain-text replies, no markdown or auto-links in v1. Installable as a window (manifest and icon, no service worker). Voice in the browser is out of scope.

## Brand Commitments
Name: AgentOS. Look direction chosen by the owner: calm and trustworthy, not a forced dark theme. Colours and typography are undecided (to be set in DESIGN.md).

## Evidence on Hand
No real screens yet. No testimonials or metrics; do not invent any. Design source of truth: docs/design/web.md and PLAN WEB 1-24.

## Product Principles
1. The approval screen is the most careful page: the exact action is shown, Refuse is first and focused.
2. Calm and readable over decorative; status is clear at a glance.
3. Works without the script; the script only adds live updates.
4. Untrusted text (model replies, tool output) is always shown escaped and as plain text.

## Accessibility & Inclusion
Keyboard and screen-reader usable; visible focus; works at phone sizes; follows the system light or dark setting. Target WCAG AA contrast.
