# Themes: contract and production plan

The web interface has eight themes: `concierge` (default), `command`, `studio`, `midnight`, `clear`, `atelier`, `grove` and `signal`, each with a light and a dark mode. A theme changes tokens only. The layout, the markup, the approval rules and the plain-text-from-outside block are the same in every theme. The mockup source of truth is `d/style.css`; the look of each theme is described in `README.md`.

## What a theme may and may not change
- May change: colours, fonts, type size, line height, measure, touch target size, radius, spacing, border weight, shadow, motion amount and the wordmark styling.
- May not change: the layout or order of anything, which button is first or focused, the approval sheet (Refuse first, focused on load, outlined in `--danger`; Approve a neutral `--strong` outline, never accent-filled and never the loudest), the dashed block that marks text from tools, email and files as plain text from outside, labels and words (state is never shown by colour alone), or the reduced-motion rule.

## Tokens every theme must define
Colour tokens are `light-dark(LIGHT, DARK)` pairs of six-digit hex values.

| Token | Use |
|---|---|
| `--bg` | page background, approval sheet |
| `--surface` | cards, message bubbles, inputs, menus |
| `--side` | sidebar and details panel |
| `--text` | body text |
| `--muted` | secondary text, placeholders |
| `--rule` | dividers only (decorative, no contrast target) |
| `--strong` | control borders, the Approve outline, the untrusted block edge |
| `--accent` | links, focus ring, primary button, avatar |
| `--on-accent` | text on `--accent` |
| `--ok` | done, connected |
| `--warn` | waiting for you, count badge |
| `--danger` | Refuse, revoke, errors |
| `--code` | code blocks, hover and selected rows |

Non-colour tokens:

| Token | Use |
|---|---|
| `--font-display` | wordmark, headings |
| `--font-detail` | small labels, times, model name |
| `--root` | root font size (percentage; scales every rem) |
| `--fs`, `--lh`, `--measure` | body size, line height, reading width |
| `--tap` | minimum touch target (at least 2.75rem) |
| `--h-weight`, `--h-size`, `--h-track` | headings |
| `--radius`, `--radius-sm`, `--btn-radius` | corners of cards, small items, buttons |
| `--border-w` | control border width |
| `--gap`, `--pad` | spacing between and inside blocks |
| `--label-case`, `--label-track` | small labels: capitals or sentence case, letter spacing |
| `--shadow` | menus, panels and sheets (`none` allowed) |
| `--motion` | 1 for normal, 0 for none; every duration is multiplied by it |
| `--wm-case`, `--wm-weight`, `--wm-track`, `--wm-suffix`, `--wm-b-style`, `--wm-b-color` | wordmark |

`--font-ui` (body text) is set by every theme; `--font-mono` (IBM Plex Mono) is shared for code and exact actions. Fonts are only the self-hosted, SIL Open Font Licence files listed with their hashes in `src/agentos/web/vendored.toml` (Newsreader, Hanken Grotesk, IBM Plex Sans, IBM Plex Mono, Bricolage Grotesque, Instrument Serif, Instrument Sans, Atkinson Hyperlegible Next, Fraunces, Source Serif 4, Familjen Grotesk), each followed by a generic fallback. No Inter, no remote fonts, no system font as the main look. Adding a font is a decision for the owner.

## Look rules (no machine-made look)
Each theme has one idea and a named palette (clay, moss, brass, bone, petrol...). Not allowed in any theme: purple, indigo or violet, blue-to-purple anything, gradients other than the picker swatches, neon cyan or lime on near-black, glow shadows, glass or blur, emoji, a cool grey-blue surface with a bright blue button.

## Contrast targets
Checked for every theme and mode (sixteen variants) with the WCAG formula, as `d/contrast.py` does today:
- 4.5:1 for text: `text`, `muted` and `accent` on `bg`, `surface`, `side` and `code`; `on-accent` on `accent`; `bg` on `warn`; `ok`, `warn` and `danger` on `surface`; `danger` on `bg`; `warn` on `side`.
- 3:1 for control borders and focus rings: `strong` on `bg`, `surface` and `side`; `accent` on `bg`, `surface` and `side`.

## How a theme is chosen in production
A per-device setting. No script, no inline style, no cookie other than the existing session cookie.

1. **Setting.** The device record (the same store that holds paired devices and their sessions) gains two fields: `theme`, one of the eight names (default `concierge`), and `mode`, one of `system`, `light`, `dark` (default `system`). They belong to the device, not to a user, so a phone and a laptop can differ and nothing hard-codes the user.
2. **Form.** The Theme item in the account menu opens a page (or the `:target` panel) holding a plain `<form method="post" action="/settings/theme">` with two radio groups, each option with its swatch and name, a CSRF token like every other form, and a Save button. The current values are pre-checked by the server. It works with no JavaScript.
3. **Route.** `POST /settings/theme` checks the session and CSRF token, accepts the two fields only if they are exactly one of the allowed names (anything else is a 400 with a plain message and nothing saved), saves them on the calling device's record, writes an audit entry (who, what, when, result), and redirects (303) back to the page it came from, or home.
4. **Rendering.** The base template writes `<html data-theme="midnight" data-mode="dark">` from the device record on every page, including sign-in after pairing. The CSS selects themes with `html[data-theme="NAME"]` and modes with `html[data-mode="light"]{color-scheme:light}` and `html[data-mode="dark"]{color-scheme:dark}`; `system` sets no override, so `color-scheme: light dark` follows the device. The mockups' `:has(#th-NAME:checked)` selectors become these attribute selectors; the token blocks are copied unchanged.
5. **Files.** One stylesheet holds the shared rules; each theme is one block (or one small file served from the same origin under the existing CSP `style-src 'self'`). No remote fonts.
6. **Approvals pages.** Still load no motion; a theme cannot turn it on.

## Tests the later build must add
Written from acceptance criteria in `docs/PLAN.md` first, in `tests/web/`.
1. Every theme block defines every token in the lists above, and every colour token is a `light-dark()` pair of valid hex colours.
2. Every contrast pair above meets its target in all sixteen variants (a port of `d/contrast.py` reading the production stylesheet).
3. The setting accepts only the eight theme names and the three mode names: anything else (empty, wrong case, extra spaces, control characters, a ninth name, a very long string) is refused with 400 and the stored value is unchanged. A property test over arbitrary strings fits here.
4. The POST needs a valid session and CSRF token; without either it changes nothing.
5. A saved choice is per device: saving on device A does not change device B, and a new device starts at `concierge` and `system`.
6. Every page renders `data-theme` and `data-mode` from the device record, and the value is one of the allowed names (never echoed from the request).
7. The choice is written to the audit log.
8. The approval page has the same markup and button order in every theme (Refuse first and autofocused, Approve not using the primary class), so a theme cannot change it.
9. The stylesheet has no `@import`, no remote URL and no font outside the vendored list, and every vendored font file matches its listed hash; the pages carry no inline style or script.
