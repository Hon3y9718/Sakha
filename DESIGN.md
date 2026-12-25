---
name: AgentOS web
description: Calm, readable control panel for one owner; approvals are the careful page.
colors:
  bg: "#f7f8f9"
  surface: "#ffffff"
  text: "#1b2128"
  muted: "#505a66"
  accent: "#1f5fa8"
  danger: "#a3261f"
rounded:
  base: "6px"
spacing:
  base: "1rem"
---

## Overview
Calm and trustworthy. A quiet cool-neutral surface with one blue accent; red only for refusal and danger. Follows the system light or dark setting (`color-scheme: light dark`). Inter (variable, self-hosted from `static/vendor/`) first, then the system stack; no remote fonts, no inline styles (CSP `style-src 'self'`). All tokens live in `src/agentos/web/static/agentos.css`.

## Colors
Ratios use the WCAG formula. Text pairs need 4.5:1; control borders and focus rings need 3:1.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | #f7f8f9 | #14181d | page |
| `--surface` | #ffffff | #1c2127 | inputs, entries |
| `--text` | #1b2128 | #e8ecf0 | body (15.3 / 15.0 on bg) |
| `--muted` | #505a66 | #a3adb9 | secondary text (6.6 / 7.8 on bg) |
| `--border` | #c9d0d8 | #3a424c | dividers only (decorative) |
| `--border-strong` | #7a8491 | #6f7b88 | control borders (3.6 / 4.1 on bg) |
| `--accent` | #1f5fa8 | #7db3ee | links, buttons (6.1 / 8.1 on bg) |
| `--on-accent` | #ffffff | #0e1a29 | text on accent (6.4 / 8.0) |
| `--danger` | #a3261f | #ff9a92 | Refuse, errors (7.4 / 7.9 on surface) |
| `--on-danger` | #ffffff | #2a0b08 | text on danger (7.4 / 9.0) |
| `--ok` | #1d6b3a | #7fd49a | OK badge (6.5 / 9.1 on surface) |
| `--warn` | #7a4b00 | #e8b15a | waiting badge (7.4 / 8.4 on surface) |
| `--code-bg` | #eef1f4 | #232a32 | actions, code (text on it 14.3 / 12.2) |
| `--focus` | #1f5fa8 | #7db3ee | focus ring (6.1 / 8.1 on bg) |

## Typography
`--font-sans` is Inter Variable (latin and latin-extended files, `font-display: swap`) followed by the system UI stack, so text shows at once and never waits for the font; `--font-mono` the system monospace stack, used only for code and exact actions. Scale: `--text-sm` 0.875rem, `--text-base` 1rem, `--text-lg` 1.25rem, `--text-xl` 1.625rem. Body line height 1.55, headings 1.25 and balanced, paragraphs capped at 70ch.

## Layout
Single column, max width `--measure` 48rem, centred. Spacing scale `--space-1` 0.25rem to `--space-8` 2rem. Touch targets at least `--tap` 2.75rem high. Tables scroll sideways on narrow screens. Long text wraps (`overflow-wrap: anywhere`).

## Shapes
One radius, `--radius` 6px. No shadows; separation comes from borders and surface tint.

## Components
- **Frame and nav:** one nav row that wraps; the AgentOS link is home; the current page's link carries `aria-current="page"` (accent colour and underline).
- **Forms:** labels above full-width fields with a strong border; visible 3px focus ring with 2px offset.
- **Buttons:** accent fill by default. On the approval page the pair is `.refuse` (outlined in danger, listed first, focused on load) and `.approve` (neutral outline, never the accent fill). Both sit in `.actions`.
- **Exact action:** `<pre>` on `--code-bg`; `pre.exact` wraps and is never clipped (`max-height: none`), so the buttons come only after all of it.
- **Badges:** `.badge` with a word inside, plus `.ok`, `.warn` or `.danger`; never colour alone.
- **Transcript:** `.entry` boxes with a `.who` label; `.entry.tool` is smaller on the code background. Model replies are plain sans text with no inner box; only tools and the exact action are monospaced.
- **Notice:** `.notice` has an accent left border on the surface colour and hides when empty; `.notice.danger` (server picks it for 4xx) uses the danger border.
- **Redaction marker:** shown as plain text like any other characters; no special styling.

## Do's and Don'ts
- Do show untrusted text as plain text in `pre` or `.entry`.
- Do keep Refuse first and visibly distinct from Approve.
- Don't use inline styles, remote fonts, `@import` or other hosts.
- Don't animate longer than 200 ms or when `prefers-reduced-motion` is set; motion is never loaded on the approvals pages.
- Don't signal state by colour alone.
