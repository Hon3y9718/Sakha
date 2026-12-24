---
name: AgentOS web
description: A chat-first assistant in one shell, eight themes; approvals are the careful, plain part.
themes: [concierge, command, studio, midnight, clear, atelier, grove, signal]
default_theme: concierge
modes: [system, light, dark]
---

## Overview
The home page is the chat. Everything else lives in the left sidebar (or the icon rail), the account
menu, the top bar and the details panel, which is the assistant's profile. Each device chooses its
theme, light or dark or system, sidebar or rail, the assistant's name and character, saved on the
server by plain forms (`/settings/theme`, `/settings/assistant`). The server writes `data-theme` and
`data-mode` on `<html>`; no script is involved.

## Tokens
Every theme defines the same tokens: thirteen colours as `light-dark()` pairs, fonts, type size,
radius, spacing, border weight, label case, shadow, motion amount and the wordmark. The list, the
contrast pairs and the look rules (no purple, gradients, glows, glass or generic blue-button look) are
in `design/mockups/THEMES.md`; the values in `src/agentos/web/static/themes.css`, shared rules in
`static/agentos.css`. Every pair meets WCAG AA (text 4.5:1, control borders and focus rings 3:1) in
all sixteen variants, checked by `tests/web/test_themes.py`.

## Typography
Self-hosted SIL OFL fonts from `static/vendor/`, listed with hashes in `vendored.toml`: each theme
has its own pairing (for example Newsreader with Hanken Grotesk for Concierge, IBM Plex Sans and
Mono for Command, Atkinson Hyperlegible Next for Clear). IBM Plex Mono is the shared monospace for
code and exact actions. No remote fonts and no system font as the main look.

## Shapes and motion
Pills for ordinary controls (inputs, top-bar buttons, chips); approval and destructive buttons use the
theme's plain `--btn-radius`. Motion is a short fade on new transcript entries (task page only) and
the character's idle bob; both stop under `prefers-reduced-motion` and in Clear (`--motion: 0`).
Nothing moves on the approval pages.

## The character
A placeholder clay character in six poses (`static/vendor/character/`), shown by class name: empty
chat, sign-in, sidebar, the waiting card, the empty approvals list, error pages. Never inside the
approval steps. The final art follows `docs/design/character-brief.md`.

## Components
- **Approval sheet:** a dialog over the page, "Step 1 of 2" then "Step 2 of 2". Refuse first,
  focused and outlined in the danger colour; Approve neutral, never the primary style. The exact
  action is shown whole, as plain text.
- **Plain text from outside:** tool output, email and file text sit in a dashed, labelled block in
  the monospace; AgentOS's own words never use it.
- **State words:** every dot or colour has its word (Running, Waiting for you, Done, Failed,
  Cancelled); colour never carries meaning alone.

## Do's and Don'ts
- Do keep untrusted text as plain text in its labelled block.
- Do keep Refuse first and visibly distinct from Approve.
- Don't use inline styles, inline scripts, remote fonts, `@import` or other hosts.
- Don't put the character, motion or pill styling in the approval steps.
