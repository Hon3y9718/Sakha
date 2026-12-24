# AgentOS web mockups

Static HTML and CSS only (no script, no network). Open `index.html`. Screenshots are in `shots/` (regenerate with `sh shoot.sh`; Chrome headless cannot go below 500px wide, so the 390px shots render the page in a 390px frame). Fonts: Inter from `src/agentos/web/static/vendor/`, plus system serif and mono stacks. All three keep Refuse first, focused and outlined in the danger colour, and Approve neutral, never accent-filled.

## A. Mission control (`a/`)
Warm dark, Inter. Status pills lead the page, a live timeline shows the running task, and the approval is one big amber-bordered card with a "Read / Decide" step marker. Wordmark: `agent` bold plus light `os` with a pulsing amber dot. Motion: soft pulse and a 6px rise, all off under reduced motion.
Tokens: `--bg #16130e`, `--surface #201b14`, `--raised #2a2419`, `--line #3a3224`, `--line-strong #8a7c62`, `--text #f3ede1`, `--muted #bdb29e`, `--accent #f2a93b`, `--on-accent #1d1300`, `--ok #86d89e`, `--warn #f2a93b`, `--danger #ff9488`, `--code #120f0a`, `--radius 14px`.

## B. Quiet concierge (`b/`)
Light paper with automatic dark, Inter body, a system serif (Iowan, Palatino, Georgia) only for the wordmark, headlines, the italic accent word and task titles. Full sentences, a greeting, generous space, one waiting item up front. Wordmark: serif "Agent" with italic green "OS".
Tokens: `--paper #faf5ec`, `--card #fffdf8`, `--ink #26221c`, `--muted #5e564a`, `--rule #e2d8c6`, `--rule-strong #857a67`, `--accent #2b5b49`, `--ok #2b6b43`, `--warn #85500a`, `--danger #a3261f`, `--code #f1eadc`; dark values are in the `prefers-color-scheme` block.

## C. Command bar (`c/`)
Cool grey with automatic dark, Inter for prose and mono for ids, times, tool calls and nav. The home is one large `>` bar with key hints; lists are dense rows with task ids and tags. Wordmark: `agentos_` with a vermilion cursor. The shortcut keys shown are a design idea, not built.
Tokens: `--bg #f2f3ef`, `--panel #fff`, `--ink #0f1114`, `--muted #4f555d`, `--line #d3d6d0`, `--line-strong #6f757d`, `--accent #b53b08`, `--ok #1d6b3a`, `--warn #7a4b00`, `--danger #a3261f`, `--code #e9ebe5`; dark values are in the `prefers-color-scheme` block.

Contrast was chosen to meet AA (text 4.5:1, borders and focus rings 3:1) but was checked by eye and by reuse of values from `DESIGN.md`, not with a tool.

## D. One design, five themes (`d/`)
Owner feedback combined B and C into one chat-first structure, then asked for five themes. Structure: the home is the conversation and one message box; a left sidebar (new task, search, a pinned "Waiting for you" group, tasks by day, account row), a top bar (sidebar toggle, title, model, spend, Aa theme, Details), an optional right details panel, an account menu (Devices, Status, Logs, History, Theme, Sign out), and a two-step approval sheet. Pages: chat-empty, chat-running, chat-details, chat-waiting, approval-step1, approval-step2, sidebar-open, sidebar-closed, menu-open, devices, status, history, logs, signout, error, signin.

Themes change tokens only: colour, fonts, type size, radius, density, border weight, shadow, motion and the wordmark. The layout, the approval rules (Refuse first, focused and outlined in the danger colour; Approve a neutral outline, never the loudest button) and the dashed "plain text from outside" block are the same in every theme. The production plan for choosing a theme is in `THEMES.md`.

### The five themes
**Concierge** (default). Warm paper, a system serif (Iowan, Palatino, Georgia) for the wordmark, headings and the italic accent word, Inter for everything else. Generous spacing, 16px corners, pill buttons. Wordmark: serif "Agent" with italic green "OS". For an owner who wants a calm assistant that writes to them in full sentences.

**Command.** Cool grey, Inter for prose and the system monospace for labels, times, ids and tool calls. Compact (15px body, tight gaps), 10px corners, square-ish 6px buttons, vermilion accent. Wordmark: `agentos_` with a vermilion cursor. For an owner who reads logs and wants more on screen.

**Studio.** Sand and clay: a warm earthy palette with a terracotta accent, a moss green for OK and a true red danger, darker and well apart from the clay accent. A rounded humanist sans (Avenir Next, then Seravek, Gill Sans, Inter) for headings, labels and the wordmark; the largest corners (24px) and pill controls; roomy spacing and sentence-case labels, no small capitals. Wordmark: lowercase bold `agentos.` with a clay "os" and full stop. For an owner who wants the tool to feel friendly and handmade rather than technical. Free webfont if wanted later: Nunito or Figtree (SIL Open Font Licence, Google Fonts and their GitHub repositories); shipped here as the system stack only.

**Midnight.** Deep ink navy, built dark-first with the strongest dark contrast of the colour themes, plus a crisp cool-white light mode. A condensed sans (Avenir Next Condensed, then DIN Condensed, Arial Narrow, Inter) for headings and the wordmark, Inter body, widely tracked capital labels, sharp 3 to 6px corners and a deep shadow on sheets. Periwinkle accent in dark, cobalt in light. Wordmark: tracked capitals `AGENTOS` with "OS" in the accent. For night use and for an owner who likes a focused, instrument-panel feel. Free webfont if wanted later: Barlow Condensed (SIL Open Font Licence, Google Fonts); shipped here as the system stack only.

**Clear.** Accessibility first. Pure white or pure black, every text and control pair at 7:1 or more (AAA), the largest type (18px root, 19px body, 1.7 line height), 2px control borders, 48px touch targets, sentence-case labels, no italics, no shadows and no animation at all even without the reduced-motion setting. Font: Atkinson Hyperlegible if installed, otherwise Verdana, then Inter. Wordmark: plain bold "AgentOS", no colour or flourish. For low vision, tired eyes, bright sunlight and anyone who wants no decoration. Free webfont if wanted later: Atkinson Hyperlegible Next (SIL Open Font Licence, Braille Institute and Google Fonts); shipped here as the system stack only.

### How it works with no JavaScript
Theme and light/dark are radio inputs in the `#theme-panel` (opened with `:target`); each theme is a block `html:has(#th-NAME:checked){...}` in `d/style.css`, and the mode radios set `color-scheme`, which `light-dark()` colours follow. The picker lists the five themes, each with a fixed three-colour swatch and its name set in its own typeface, plus System, Light and Dark. Sidebar, drawer and details panel are checkbox toggles (`#nav-hide`, `#nav-show`, `#info-show`, each inside a labelled button that is the real focusable input); the account menu and tool rows are `details/summary`. Everything is keyboard operable with a visible 3px focus ring. No inline styles, no script. Motion is off under `prefers-reduced-motion`, and the Clear theme sets `--motion:0`, which makes every animation and transition zero length. In these static files a choice is not remembered between pages; in production it is a per-device setting (see `THEMES.md`).

### Tokens
Every theme block defines every token below; `d/contrast.py` fails if one is missing.

| Token | Concierge | Command | Studio | Midnight | Clear |
|---|---|---|---|---|---|
| `--bg` light / dark | #faf5ec / #1b1914 | #f2f3ef / #0c0e11 | #f6eee3 / #1d1712 | #f4f6fb / #0a1022 | #ffffff / #000000 |
| `--surface` | #fffdf8 / #24211a | #ffffff / #14171b | #fffaf2 / #272019 | #ffffff / #111a31 | #ffffff / #0c0c0c |
| `--side` | #f2ebdc / #15130e | #e8eae4 / #101317 | #eee2d0 / #16110d | #e7ecf7 / #060b19 | #f2f3f5 / #121417 |
| `--text` | #26221c / #f0e9db | #0f1114 / #e9ecef | #2b2019 / #f3e7da | #0b1530 / #eef2ff | #000000 / #ffffff |
| `--muted` | #5e564a / #bbb09d | #4f555d / #a1a9b3 | #66574a / #c4b3a2 | #46516b / #aab5d1 | #373b42 / #d4d8de |
| `--rule` (decorative) | #e2d8c6 / #3b362b | #d3d6d0 / #272c33 | #e3d3bd / #3e3329 | #d3dbeb / #1f2a47 | #767c86 / #80868f |
| `--strong` (control borders) | #857a67 / #8d826e | #6f757d / #78818c | #8c7a66 / #958270 | #646f8a / #6e7ea6 | #3d4249 / #b4bac3 |
| `--accent` (links, focus, primary) | #2b5b49 / #8fd0b2 | #b53b08 / #ff9466 | #9a4416 / #f2a57a | #2847c9 / #9db4ff | #003da6 / #8cc8ff |
| `--on-accent` | #ffffff / #0d1f17 | #ffffff / #1f0b00 | #ffffff / #2a1206 | #ffffff / #08102a | #ffffff / #000000 |
| `--ok` | #2b6b43 / #8fd69f | #1d6b3a / #7fd49a | #38672c / #a6d78f | #11693c / #7fe0a9 | #0b5526 / #8ff0ac |
| `--warn` | #85500a / #e8b15a | #7a4b00 / #e8b15a | #80520c / #eec27a | #7a4b00 / #f5c76a | #633b00 / #ffd47e |
| `--danger` | #a3261f / #ff9a92 | #a3261f / #ff9a92 | #b0101c / #ff7b7b | #a3261f / #ff9a92 | #9b0d0d / #ffaaa3 |
| `--code` (code, hover) | #f1eadc / #2d2920 | #e9ebe5 / #1b1f25 | #f0e5d5 / #30271f | #e8edf8 / #18223d | #eceef1 / #1d2025 |
| `--font-display` | system serif | `--font-ui` (Inter) | Avenir Next stack | Avenir Next Condensed stack | `--font-ui` (Atkinson, Verdana) |
| `--font-detail` | Inter | system mono | Avenir Next stack | Inter | Atkinson, Verdana |
| `--root` / `--fs` / `--lh` | 100% / 17px / 1.65 | 100% / 15px / 1.5 | 100% / 17px / 1.7 | 100% / 16px / 1.6 | 112.5% / 19px / 1.7 |
| `--measure` | 44rem | 52rem | 42rem | 48rem | 40rem |
| `--tap` | 2.75rem | 2.75rem | 2.75rem | 2.75rem | 3rem (48px+) |
| `--h-weight` / `--h-size` | 400 / up to 2.6rem | 700 / up to 1.8rem | 600 / up to 2.5rem | 600 / up to 2.75rem | 700 / up to 2.2rem |
| `--radius` / `--radius-sm` / `--btn-radius` | 16 / 10 / pill | 10 / 6 / 6px | 24 / 14 / pill | 6 / 3 / 3px | 6 / 4 / 6px |
| `--border-w` | 1.5px | 1.5px | 1.5px | 1.5px | 2px |
| `--gap` / `--pad` | 1.5 / 1.1rem | .9 / .8rem | 1.6 / 1.25rem | 1.2 / 1rem | 1.4 / 1.1rem |
| `--label-case` / `--label-track` | capitals / .1em | capitals / .1em | none / 0 | capitals / .16em | none / 0 |
| `--shadow` | soft | soft | warm soft | deep | none |
| `--motion` | 1 | 1 | 1 | 1 | 0 |
| wordmark (`--wm-case --wm-weight --wm-track --wm-suffix --wm-b-style --wm-b-color`) | Agent*OS*, serif, italic green | agentos_ | agentos. clay "os" | AGENTOS tracked, accent "OS" | AgentOS bold, plain |

Pages are generated by `d/build.py` (plain Python: `python3 d/build.py`). `shoot_d.sh` builds all ten variants into a temp folder and writes screenshots to `shots/d/` (kept local, not committed): every page in concierge-light at 1280 and 390, chat-running and approval-step1 in all ten variants at both widths, and chat-empty for every theme in light.

### Contrast (computed by `python3 d/contrast.py`, WCAG formula)
Text pairs need 4.5, control borders and focus rings 3. All 240 pairs pass. Lowest pair per variant:

| Theme | Mode | Lowest text pair | Lowest border or focus pair |
|---|---|---|---|
| concierge | light | 5.6 waiting title on sidebar | 3.6 control border on sidebar |
| concierge | dark | 6.8 secondary text on code | 4.2 control border on cards |
| command | light | 4.8 links on sidebar | 3.8 control border on sidebar |
| command | dark | 7.0 secondary text on code | 4.6 control border on cards |
| studio | light | 5.1 links on sidebar | 3.2 control border on sidebar |
| studio | dark | 7.2 secondary text on code | 4.4 control border on cards |
| midnight | light | 6.3 links on sidebar | 4.2 control border on sidebar |
| midnight | dark | 7.7 secondary text on code | 4.3 control border on cards |
| clear | light | 8.1 links on code | 8.5 focus ring on sidebar |
| clear | dark | 9.2 links on code | 9.4 control border on sidebar |

Full table:

| Theme | Mode | Pair | Ratio | Needs | Result |
|---|---|---|---|---|---|
| concierge | light | body text on page (`text` on `bg`) | 14.6 | 4.5 | pass |
| concierge | light | text on cards (`text` on `surface`) | 15.6 | 4.5 | pass |
| concierge | light | text on sidebar (`text` on `side`) | 13.3 | 4.5 | pass |
| concierge | light | text on code and hover (`text` on `code`) | 13.2 | 4.5 | pass |
| concierge | light | secondary text on page (`muted` on `bg`) | 6.7 | 4.5 | pass |
| concierge | light | secondary text on cards (`muted` on `surface`) | 7.1 | 4.5 | pass |
| concierge | light | secondary text on sidebar (`muted` on `side`) | 6.1 | 4.5 | pass |
| concierge | light | secondary text on code (`muted` on `code`) | 6.0 | 4.5 | pass |
| concierge | light | links on page (`accent` on `bg`) | 7.2 | 4.5 | pass |
| concierge | light | links on sidebar (`accent` on `side`) | 6.6 | 4.5 | pass |
| concierge | light | links on code (`accent` on `code`) | 6.5 | 4.5 | pass |
| concierge | light | text on primary button (`on-accent` on `accent`) | 7.8 | 4.5 | pass |
| concierge | light | count badge text (`bg` on `warn`) | 6.1 | 4.5 | pass |
| concierge | light | OK chip (`ok` on `surface`) | 6.3 | 4.5 | pass |
| concierge | light | waiting chip (`warn` on `surface`) | 6.6 | 4.5 | pass |
| concierge | light | Refuse and danger (`danger` on `surface`) | 7.2 | 4.5 | pass |
| concierge | light | Refuse on sheet (`danger` on `bg`) | 6.8 | 4.5 | pass |
| concierge | light | waiting group title (`warn` on `side`) | 5.6 | 4.5 | pass |
| concierge | light | control border on page (`strong` on `bg`) | 3.9 | 3.0 | pass |
| concierge | light | control border on cards (`strong` on `surface`) | 4.2 | 3.0 | pass |
| concierge | light | control border on sidebar (`strong` on `side`) | 3.6 | 3.0 | pass |
| concierge | light | focus ring on page (`accent` on `bg`) | 7.2 | 3.0 | pass |
| concierge | light | focus ring on cards (`accent` on `surface`) | 7.7 | 3.0 | pass |
| concierge | light | focus ring on sidebar (`accent` on `side`) | 6.6 | 3.0 | pass |
| concierge | dark | body text on page (`text` on `bg`) | 14.5 | 4.5 | pass |
| concierge | dark | text on cards (`text` on `surface`) | 13.3 | 4.5 | pass |
| concierge | dark | text on sidebar (`text` on `side`) | 15.4 | 4.5 | pass |
| concierge | dark | text on code and hover (`text` on `code`) | 12.0 | 4.5 | pass |
| concierge | dark | secondary text on page (`muted` on `bg`) | 8.2 | 4.5 | pass |
| concierge | dark | secondary text on cards (`muted` on `surface`) | 7.5 | 4.5 | pass |
| concierge | dark | secondary text on sidebar (`muted` on `side`) | 8.7 | 4.5 | pass |
| concierge | dark | secondary text on code (`muted` on `code`) | 6.8 | 4.5 | pass |
| concierge | dark | links on page (`accent` on `bg`) | 9.9 | 4.5 | pass |
| concierge | dark | links on sidebar (`accent` on `side`) | 10.5 | 4.5 | pass |
| concierge | dark | links on code (`accent` on `code`) | 8.2 | 4.5 | pass |
| concierge | dark | text on primary button (`on-accent` on `accent`) | 9.7 | 4.5 | pass |
| concierge | dark | count badge text (`bg` on `warn`) | 9.1 | 4.5 | pass |
| concierge | dark | OK chip (`ok` on `surface`) | 9.4 | 4.5 | pass |
| concierge | dark | waiting chip (`warn` on `surface`) | 8.3 | 4.5 | pass |
| concierge | dark | Refuse and danger (`danger` on `surface`) | 7.9 | 4.5 | pass |
| concierge | dark | Refuse on sheet (`danger` on `bg`) | 8.6 | 4.5 | pass |
| concierge | dark | waiting group title (`warn` on `side`) | 9.6 | 4.5 | pass |
| concierge | dark | control border on page (`strong` on `bg`) | 4.6 | 3.0 | pass |
| concierge | dark | control border on cards (`strong` on `surface`) | 4.2 | 3.0 | pass |
| concierge | dark | control border on sidebar (`strong` on `side`) | 4.9 | 3.0 | pass |
| concierge | dark | focus ring on page (`accent` on `bg`) | 9.9 | 3.0 | pass |
| concierge | dark | focus ring on cards (`accent` on `surface`) | 9.1 | 3.0 | pass |
| concierge | dark | focus ring on sidebar (`accent` on `side`) | 10.5 | 3.0 | pass |
| command | light | body text on page (`text` on `bg`) | 17.0 | 4.5 | pass |
| command | light | text on cards (`text` on `surface`) | 18.9 | 4.5 | pass |
| command | light | text on sidebar (`text` on `side`) | 15.6 | 4.5 | pass |
| command | light | text on code and hover (`text` on `code`) | 15.7 | 4.5 | pass |
| command | light | secondary text on page (`muted` on `bg`) | 6.8 | 4.5 | pass |
| command | light | secondary text on cards (`muted` on `surface`) | 7.5 | 4.5 | pass |
| command | light | secondary text on sidebar (`muted` on `side`) | 6.2 | 4.5 | pass |
| command | light | secondary text on code (`muted` on `code`) | 6.3 | 4.5 | pass |
| command | light | links on page (`accent` on `bg`) | 5.2 | 4.5 | pass |
| command | light | links on sidebar (`accent` on `side`) | 4.8 | 4.5 | pass |
| command | light | links on code (`accent` on `code`) | 4.9 | 4.5 | pass |
| command | light | text on primary button (`on-accent` on `accent`) | 5.8 | 4.5 | pass |
| command | light | count badge text (`bg` on `warn`) | 6.6 | 4.5 | pass |
| command | light | OK chip (`ok` on `surface`) | 6.5 | 4.5 | pass |
| command | light | waiting chip (`warn` on `surface`) | 7.4 | 4.5 | pass |
| command | light | Refuse and danger (`danger` on `surface`) | 7.4 | 4.5 | pass |
| command | light | Refuse on sheet (`danger` on `bg`) | 6.6 | 4.5 | pass |
| command | light | waiting group title (`warn` on `side`) | 6.1 | 4.5 | pass |
| command | light | control border on page (`strong` on `bg`) | 4.2 | 3.0 | pass |
| command | light | control border on cards (`strong` on `surface`) | 4.6 | 3.0 | pass |
| command | light | control border on sidebar (`strong` on `side`) | 3.8 | 3.0 | pass |
| command | light | focus ring on page (`accent` on `bg`) | 5.2 | 3.0 | pass |
| command | light | focus ring on cards (`accent` on `surface`) | 5.8 | 3.0 | pass |
| command | light | focus ring on sidebar (`accent` on `side`) | 4.8 | 3.0 | pass |
| command | dark | body text on page (`text` on `bg`) | 16.3 | 4.5 | pass |
| command | dark | text on cards (`text` on `surface`) | 15.2 | 4.5 | pass |
| command | dark | text on sidebar (`text` on `side`) | 15.7 | 4.5 | pass |
| command | dark | text on code and hover (`text` on `code`) | 14.0 | 4.5 | pass |
| command | dark | secondary text on page (`muted` on `bg`) | 8.1 | 4.5 | pass |
| command | dark | secondary text on cards (`muted` on `surface`) | 7.6 | 4.5 | pass |
| command | dark | secondary text on sidebar (`muted` on `side`) | 7.8 | 4.5 | pass |
| command | dark | secondary text on code (`muted` on `code`) | 7.0 | 4.5 | pass |
| command | dark | links on page (`accent` on `bg`) | 8.9 | 4.5 | pass |
| command | dark | links on sidebar (`accent` on `side`) | 8.6 | 4.5 | pass |
| command | dark | links on code (`accent` on `code`) | 7.6 | 4.5 | pass |
| command | dark | text on primary button (`on-accent` on `accent`) | 8.8 | 4.5 | pass |
| command | dark | count badge text (`bg` on `warn`) | 10.0 | 4.5 | pass |
| command | dark | OK chip (`ok` on `surface`) | 10.1 | 4.5 | pass |
| command | dark | waiting chip (`warn` on `surface`) | 9.3 | 4.5 | pass |
| command | dark | Refuse and danger (`danger` on `surface`) | 8.8 | 4.5 | pass |
| command | dark | Refuse on sheet (`danger` on `bg`) | 9.5 | 4.5 | pass |
| command | dark | waiting group title (`warn` on `side`) | 9.6 | 4.5 | pass |
| command | dark | control border on page (`strong` on `bg`) | 4.9 | 3.0 | pass |
| command | dark | control border on cards (`strong` on `surface`) | 4.6 | 3.0 | pass |
| command | dark | control border on sidebar (`strong` on `side`) | 4.7 | 3.0 | pass |
| command | dark | focus ring on page (`accent` on `bg`) | 8.9 | 3.0 | pass |
| command | dark | focus ring on cards (`accent` on `surface`) | 8.3 | 3.0 | pass |
| command | dark | focus ring on sidebar (`accent` on `side`) | 8.6 | 3.0 | pass |
| studio | light | body text on page (`text` on `bg`) | 13.8 | 4.5 | pass |
| studio | light | text on cards (`text` on `surface`) | 15.3 | 4.5 | pass |
| studio | light | text on sidebar (`text` on `side`) | 12.4 | 4.5 | pass |
| studio | light | text on code and hover (`text` on `code`) | 12.8 | 4.5 | pass |
| studio | light | secondary text on page (`muted` on `bg`) | 6.0 | 4.5 | pass |
| studio | light | secondary text on cards (`muted` on `surface`) | 6.7 | 4.5 | pass |
| studio | light | secondary text on sidebar (`muted` on `side`) | 5.4 | 4.5 | pass |
| studio | light | secondary text on code (`muted` on `code`) | 5.6 | 4.5 | pass |
| studio | light | links on page (`accent` on `bg`) | 5.7 | 4.5 | pass |
| studio | light | links on sidebar (`accent` on `side`) | 5.1 | 4.5 | pass |
| studio | light | links on code (`accent` on `code`) | 5.3 | 4.5 | pass |
| studio | light | text on primary button (`on-accent` on `accent`) | 6.5 | 4.5 | pass |
| studio | light | count badge text (`bg` on `warn`) | 5.8 | 4.5 | pass |
| studio | light | OK chip (`ok` on `surface`) | 6.4 | 4.5 | pass |
| studio | light | waiting chip (`warn` on `surface`) | 6.5 | 4.5 | pass |
| studio | light | Refuse and danger (`danger` on `surface`) | 6.9 | 4.5 | pass |
| studio | light | Refuse on sheet (`danger` on `bg`) | 6.2 | 4.5 | pass |
| studio | light | waiting group title (`warn` on `side`) | 5.2 | 4.5 | pass |
| studio | light | control border on page (`strong` on `bg`) | 3.6 | 3.0 | pass |
| studio | light | control border on cards (`strong` on `surface`) | 4.0 | 3.0 | pass |
| studio | light | control border on sidebar (`strong` on `side`) | 3.2 | 3.0 | pass |
| studio | light | focus ring on page (`accent` on `bg`) | 5.7 | 3.0 | pass |
| studio | light | focus ring on cards (`accent` on `surface`) | 6.3 | 3.0 | pass |
| studio | light | focus ring on sidebar (`accent` on `side`) | 5.1 | 3.0 | pass |
| studio | dark | body text on page (`text` on `bg`) | 14.6 | 4.5 | pass |
| studio | dark | text on cards (`text` on `surface`) | 13.2 | 4.5 | pass |
| studio | dark | text on sidebar (`text` on `side`) | 15.4 | 4.5 | pass |
| studio | dark | text on code and hover (`text` on `code`) | 12.0 | 4.5 | pass |
| studio | dark | secondary text on page (`muted` on `bg`) | 8.7 | 4.5 | pass |
| studio | dark | secondary text on cards (`muted` on `surface`) | 7.9 | 4.5 | pass |
| studio | dark | secondary text on sidebar (`muted` on `side`) | 9.2 | 4.5 | pass |
| studio | dark | secondary text on code (`muted` on `code`) | 7.2 | 4.5 | pass |
| studio | dark | links on page (`accent` on `bg`) | 8.8 | 4.5 | pass |
| studio | dark | links on sidebar (`accent` on `side`) | 9.3 | 4.5 | pass |
| studio | dark | links on code (`accent` on `code`) | 7.3 | 4.5 | pass |
| studio | dark | text on primary button (`on-accent` on `accent`) | 8.8 | 4.5 | pass |
| studio | dark | count badge text (`bg` on `warn`) | 10.7 | 4.5 | pass |
| studio | dark | OK chip (`ok` on `surface`) | 9.7 | 4.5 | pass |
| studio | dark | waiting chip (`warn` on `surface`) | 9.7 | 4.5 | pass |
| studio | dark | Refuse and danger (`danger` on `surface`) | 6.4 | 4.5 | pass |
| studio | dark | Refuse on sheet (`danger` on `bg`) | 7.1 | 4.5 | pass |
| studio | dark | waiting group title (`warn` on `side`) | 11.3 | 4.5 | pass |
| studio | dark | control border on page (`strong` on `bg`) | 4.8 | 3.0 | pass |
| studio | dark | control border on cards (`strong` on `surface`) | 4.4 | 3.0 | pass |
| studio | dark | control border on sidebar (`strong` on `side`) | 5.1 | 3.0 | pass |
| studio | dark | focus ring on page (`accent` on `bg`) | 8.8 | 3.0 | pass |
| studio | dark | focus ring on cards (`accent` on `surface`) | 8.0 | 3.0 | pass |
| studio | dark | focus ring on sidebar (`accent` on `side`) | 9.3 | 3.0 | pass |
| midnight | light | body text on page (`text` on `bg`) | 16.7 | 4.5 | pass |
| midnight | light | text on cards (`text` on `surface`) | 18.0 | 4.5 | pass |
| midnight | light | text on sidebar (`text` on `side`) | 15.2 | 4.5 | pass |
| midnight | light | text on code and hover (`text` on `code`) | 15.4 | 4.5 | pass |
| midnight | light | secondary text on page (`muted` on `bg`) | 7.3 | 4.5 | pass |
| midnight | light | secondary text on cards (`muted` on `surface`) | 7.9 | 4.5 | pass |
| midnight | light | secondary text on sidebar (`muted` on `side`) | 6.7 | 4.5 | pass |
| midnight | light | secondary text on code (`muted` on `code`) | 6.8 | 4.5 | pass |
| midnight | light | links on page (`accent` on `bg`) | 6.9 | 4.5 | pass |
| midnight | light | links on sidebar (`accent` on `side`) | 6.3 | 4.5 | pass |
| midnight | light | links on code (`accent` on `code`) | 6.3 | 4.5 | pass |
| midnight | light | text on primary button (`on-accent` on `accent`) | 7.4 | 4.5 | pass |
| midnight | light | count badge text (`bg` on `warn`) | 6.9 | 4.5 | pass |
| midnight | light | OK chip (`ok` on `surface`) | 6.8 | 4.5 | pass |
| midnight | light | waiting chip (`warn` on `surface`) | 7.4 | 4.5 | pass |
| midnight | light | Refuse and danger (`danger` on `surface`) | 7.4 | 4.5 | pass |
| midnight | light | Refuse on sheet (`danger` on `bg`) | 6.8 | 4.5 | pass |
| midnight | light | waiting group title (`warn` on `side`) | 6.3 | 4.5 | pass |
| midnight | light | control border on page (`strong` on `bg`) | 4.6 | 3.0 | pass |
| midnight | light | control border on cards (`strong` on `surface`) | 5.0 | 3.0 | pass |
| midnight | light | control border on sidebar (`strong` on `side`) | 4.2 | 3.0 | pass |
| midnight | light | focus ring on page (`accent` on `bg`) | 6.9 | 3.0 | pass |
| midnight | light | focus ring on cards (`accent` on `surface`) | 7.4 | 3.0 | pass |
| midnight | light | focus ring on sidebar (`accent` on `side`) | 6.3 | 3.0 | pass |
| midnight | dark | body text on page (`text` on `bg`) | 16.9 | 4.5 | pass |
| midnight | dark | text on cards (`text` on `surface`) | 15.4 | 4.5 | pass |
| midnight | dark | text on sidebar (`text` on `side`) | 17.6 | 4.5 | pass |
| midnight | dark | text on code and hover (`text` on `code`) | 14.1 | 4.5 | pass |
| midnight | dark | secondary text on page (`muted` on `bg`) | 9.2 | 4.5 | pass |
| midnight | dark | secondary text on cards (`muted` on `surface`) | 8.4 | 4.5 | pass |
| midnight | dark | secondary text on sidebar (`muted` on `side`) | 9.6 | 4.5 | pass |
| midnight | dark | secondary text on code (`muted` on `code`) | 7.7 | 4.5 | pass |
| midnight | dark | links on page (`accent` on `bg`) | 9.4 | 4.5 | pass |
| midnight | dark | links on sidebar (`accent` on `side`) | 9.7 | 4.5 | pass |
| midnight | dark | links on code (`accent` on `code`) | 7.8 | 4.5 | pass |
| midnight | dark | text on primary button (`on-accent` on `accent`) | 9.3 | 4.5 | pass |
| midnight | dark | count badge text (`bg` on `warn`) | 11.9 | 4.5 | pass |
| midnight | dark | OK chip (`ok` on `surface`) | 10.8 | 4.5 | pass |
| midnight | dark | waiting chip (`warn` on `surface`) | 10.9 | 4.5 | pass |
| midnight | dark | Refuse and danger (`danger` on `surface`) | 8.5 | 4.5 | pass |
| midnight | dark | Refuse on sheet (`danger` on `bg`) | 9.3 | 4.5 | pass |
| midnight | dark | waiting group title (`warn` on `side`) | 12.4 | 4.5 | pass |
| midnight | dark | control border on page (`strong` on `bg`) | 4.7 | 3.0 | pass |
| midnight | dark | control border on cards (`strong` on `surface`) | 4.3 | 3.0 | pass |
| midnight | dark | control border on sidebar (`strong` on `side`) | 4.9 | 3.0 | pass |
| midnight | dark | focus ring on page (`accent` on `bg`) | 9.4 | 3.0 | pass |
| midnight | dark | focus ring on cards (`accent` on `surface`) | 8.6 | 3.0 | pass |
| midnight | dark | focus ring on sidebar (`accent` on `side`) | 9.7 | 3.0 | pass |
| clear | light | body text on page (`text` on `bg`) | 21.0 | 4.5 | pass |
| clear | light | text on cards (`text` on `surface`) | 21.0 | 4.5 | pass |
| clear | light | text on sidebar (`text` on `side`) | 18.9 | 4.5 | pass |
| clear | light | text on code and hover (`text` on `code`) | 18.1 | 4.5 | pass |
| clear | light | secondary text on page (`muted` on `bg`) | 11.2 | 4.5 | pass |
| clear | light | secondary text on cards (`muted` on `surface`) | 11.2 | 4.5 | pass |
| clear | light | secondary text on sidebar (`muted` on `side`) | 10.1 | 4.5 | pass |
| clear | light | secondary text on code (`muted` on `code`) | 9.7 | 4.5 | pass |
| clear | light | links on page (`accent` on `bg`) | 9.5 | 4.5 | pass |
| clear | light | links on sidebar (`accent` on `side`) | 8.5 | 4.5 | pass |
| clear | light | links on code (`accent` on `code`) | 8.1 | 4.5 | pass |
| clear | light | text on primary button (`on-accent` on `accent`) | 9.5 | 4.5 | pass |
| clear | light | count badge text (`bg` on `warn`) | 9.7 | 4.5 | pass |
| clear | light | OK chip (`ok` on `surface`) | 9.0 | 4.5 | pass |
| clear | light | waiting chip (`warn` on `surface`) | 9.7 | 4.5 | pass |
| clear | light | Refuse and danger (`danger` on `surface`) | 8.5 | 4.5 | pass |
| clear | light | Refuse on sheet (`danger` on `bg`) | 8.5 | 4.5 | pass |
| clear | light | waiting group title (`warn` on `side`) | 8.8 | 4.5 | pass |
| clear | light | control border on page (`strong` on `bg`) | 10.1 | 3.0 | pass |
| clear | light | control border on cards (`strong` on `surface`) | 10.1 | 3.0 | pass |
| clear | light | control border on sidebar (`strong` on `side`) | 9.1 | 3.0 | pass |
| clear | light | focus ring on page (`accent` on `bg`) | 9.5 | 3.0 | pass |
| clear | light | focus ring on cards (`accent` on `surface`) | 9.5 | 3.0 | pass |
| clear | light | focus ring on sidebar (`accent` on `side`) | 8.5 | 3.0 | pass |
| clear | dark | body text on page (`text` on `bg`) | 21.0 | 4.5 | pass |
| clear | dark | text on cards (`text` on `surface`) | 19.6 | 4.5 | pass |
| clear | dark | text on sidebar (`text` on `side`) | 18.5 | 4.5 | pass |
| clear | dark | text on code and hover (`text` on `code`) | 16.3 | 4.5 | pass |
| clear | dark | secondary text on page (`muted` on `bg`) | 14.7 | 4.5 | pass |
| clear | dark | secondary text on cards (`muted` on `surface`) | 13.7 | 4.5 | pass |
| clear | dark | secondary text on sidebar (`muted` on `side`) | 12.9 | 4.5 | pass |
| clear | dark | secondary text on code (`muted` on `code`) | 11.4 | 4.5 | pass |
| clear | dark | links on page (`accent` on `bg`) | 11.8 | 4.5 | pass |
| clear | dark | links on sidebar (`accent` on `side`) | 10.4 | 4.5 | pass |
| clear | dark | links on code (`accent` on `code`) | 9.2 | 4.5 | pass |
| clear | dark | text on primary button (`on-accent` on `accent`) | 11.8 | 4.5 | pass |
| clear | dark | count badge text (`bg` on `warn`) | 15.0 | 4.5 | pass |
| clear | dark | OK chip (`ok` on `surface`) | 14.2 | 4.5 | pass |
| clear | dark | waiting chip (`warn` on `surface`) | 13.9 | 4.5 | pass |
| clear | dark | Refuse and danger (`danger` on `surface`) | 10.7 | 4.5 | pass |
| clear | dark | Refuse on sheet (`danger` on `bg`) | 11.5 | 4.5 | pass |
| clear | dark | waiting group title (`warn` on `side`) | 13.2 | 4.5 | pass |
| clear | dark | control border on page (`strong` on `bg`) | 10.8 | 3.0 | pass |
| clear | dark | control border on cards (`strong` on `surface`) | 10.0 | 3.0 | pass |
| clear | dark | control border on sidebar (`strong` on `side`) | 9.4 | 3.0 | pass |
| clear | dark | focus ring on page (`accent` on `bg`) | 11.8 | 3.0 | pass |
| clear | dark | focus ring on cards (`accent` on `surface`) | 11.0 | 3.0 | pass |
| clear | dark | focus ring on sidebar (`accent` on `side`) | 10.4 | 3.0 | pass |
