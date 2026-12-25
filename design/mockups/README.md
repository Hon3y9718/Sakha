# AgentOS web mockups

Static HTML and CSS only (no script, no network). Open `index.html`. Screenshots are in `shots/` (regenerate with `sh shoot.sh`; Chrome headless cannot go below 500px wide, so the 390px shots render the page in a 390px frame). Fonts: directions A to C used Inter and system stacks; direction D replaced them (see below). All three keep Refuse first, focused and outlined in the danger colour, and Approve neutral, never accent-filled.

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

## D. One design, eight themes (`d/`)
Owner feedback combined B and C into one chat-first structure, then asked for eight themes (five of ours and three from a second designer's prototype), with no Inter and nothing that looks machine-made. Structure: the home is the conversation and one message box; a left sidebar (new task, search, a pinned "Waiting for you" group, tasks by day, account row), a top bar (sidebar toggle, title, model, spend, Aa theme, Details), an optional right details panel, an account menu (Devices, Status, Logs, History, Theme, Sign out), and a two-step approval sheet. Pages: chat-empty, chat-running, chat-details, chat-waiting, approval-step1, approval-step2, sidebar-open, sidebar-closed, menu-open, devices, status, history, logs, signout, error, signin.

Themes change tokens only: colour, fonts, type size, radius, density, border weight, shadow, motion and the wordmark. The layout, the approval rules (Refuse first, focused and outlined in the danger colour; Approve a neutral outline, never the loudest button) and the dashed "plain text from outside" block are the same in every theme. The production plan for choosing a theme is in `THEMES.md`.

### The eight themes
Each has one idea, a named palette and its own font pairing. All fonts are free (SIL Open Font Licence), self-hosted from `src/agentos/web/static/vendor/` and listed with their hashes in `src/agentos/web/vendored.toml`; a browser downloads only the fonts of the theme in use. IBM Plex Mono is the shared monospace for code and exact actions. No Inter, no system font as the main look, no gradients, glows, blur or purple. Changes made to the second designer's colours to pass AA: muted text #68716a to #5a635c, control borders #9ca69c to #79837a (dark #647168 to #7c897f), Atelier's waiting colour #8b6122 to #7f5819; their dark mode used one accent for all three themes, so Atelier (#d8b596) and Signal (#9fc6b9) got their own.

**Concierge** (default): letterpress paper and bottle green. Newsreader (a text serif drawn for reading on screens) for the wordmark, headings and the italic accent word; Hanken Grotesk, a warm grotesque, for everything else. Generous spacing, 16px corners, pill buttons. Wordmark: "Agent" with an italic green "OS". For an owner who wants a calm assistant that writes in full sentences.

**Command**: graphite and bone with a safety-orange mark, like a machinist's log book. IBM Plex Sans for prose and IBM Plex Mono for labels, times, ids and tool calls: one engineered family. Compact (15px body), 8px corners, 4px buttons. Wordmark: `agentos_` with an orange cursor. For an owner who reads logs and wants more on screen. Replaces the earlier cool grey.

**Studio**: sand, clay and moss, a potter's workshop. Bricolage Grotesque, a sans with ink-trap quirks, for headings, labels and the wordmark; Hanken Grotesk body. The roundest corners (24px), pill controls, sentence-case labels. Danger is a true red (#b0101c), well apart from the clay accent. Wordmark: lowercase bold `agentos.` with a clay "os" and full stop.

**Midnight**: lamp-black ink and brass, a desk at night; built dark-first, with a bone-paper light mode. Instrument Serif (a condensed display serif) for large headings and an italic brass "OS"; Instrument Sans body; tracked capital labels; sharp 3 to 6px corners. Waiting uses copper so it never looks like the brass accent. Replaces the earlier navy and periwinkle.

**Clear**: black ink on white print, nothing but the words. Atkinson Hyperlegible Next (designed by the Braille Institute for low vision) throughout. Every pair at 7:1 or more, 18px root and 19px body, 2px borders, 48px targets, the accent is the ink itself (links stay underlined), no italics, no shadows and no animation. Wordmark: plain heavy "AgentOS".

**Atelier** (from the second designer): bone and walnut, an engraver's bench. Fraunces, a soft old-style serif, at a light weight for headings and an italic walnut "OS"; Hanken Grotesk body; 20px cards and 12px buttons; hairline borders, no shadows.

**Grove** (from the second designer): sage, moss and bark, a reading room in a glasshouse. Source Serif 4 for body and headings, so long replies read like a book; Hanken Grotesk only for small labels; pill buttons, hairline borders. Wordmark: lowercase with an italic moss "os".

**Signal** (from the second designer, recoloured): kraft paper and petrol ink, like wayfinding signs. Familjen Grotesk for text, IBM Plex Mono for details, capital labels, 4 to 6px corners. Wordmark: capitals `AGENTOS` with "OS" in petrol. The prototype's steel blue was replaced by petrol (a dark green-blue) to avoid the generic blue-button look.

### How it works with no JavaScript
Theme and light/dark are radio inputs in the `#theme-panel` (opened with `:target`); each theme is a block `html:has(#th-NAME:checked){...}` in `d/style.css`, and the mode radios set `color-scheme`, which `light-dark()` colours follow. The picker lists the eight themes, each with a fixed three-colour swatch and its name set in its own typeface, plus System, Light and Dark. Sidebar, drawer and details panel are checkbox toggles (`#nav-hide`, `#nav-show`, `#info-show`, each inside a labelled button that is the real focusable input); the account menu and tool rows are `details/summary`. Everything is keyboard operable with a visible 3px focus ring. No inline styles, no script. Motion is off under `prefers-reduced-motion`, and the Clear theme sets `--motion:0`, which makes every animation and transition zero length. In these static files a choice is not remembered between pages; in production it is a per-device setting (see `THEMES.md`).

### Tokens
Every theme block defines every token THEMES.md lists; `d/contrast.py` fails if one is missing. Main values:

| Token | Concierge | Command | Studio | Midnight | Clear | Atelier | Grove | Signal |
|---|---|---|---|---|---|---|---|---|
| `--bg` light / dark | #faf5ec / #1b1914 | #eeebe3 / #161513 | #f6eee3 / #1d1712 | #f3efe6 / #12110f | #ffffff / #000000 | #f5f1ea / #1a1612 | #f4f3ef / #171c1a | #efe6d2 / #141a1a |
| `--surface` light / dark | #fffdf8 / #24211a | #f9f7f2 / #1f1e1b | #fffaf2 / #272019 | #fbf8f1 / #1b1a17 | #ffffff / #0c0c0c | #fffcf6 / #231e19 | #fbfcf7 / #202724 | #fbf6ea / #1c2323 |
| `--side` light / dark | #f2ebdc / #15130e | #e4e0d6 / #121110 | #eee2d0 / #16110d | #e9e3d6 / #0c0b0a | #f2f2f2 / #141414 | #ece6db / #14110e | #edf0e8 / #121614 | #e6dbc3 / #0f1414 |
| `--text` light / dark | #26221c / #f0e9db | #1a1917 / #ece8df | #2b2019 / #f3e7da | #16130f / #efe9dc | #000000 / #ffffff | #231d17 / #f1e9de | #202723 / #edf1eb | #1b1814 / #e9e4d6 |
| `--muted` light / dark | #5e564a / #bbb09d | #55524b / #aba596 | #66574a / #c4b3a2 | #514a3f / #b3aa98 | #383838 / #d6d6d6 | #5e554b / #b5a998 | #5a635c / #a9b4aa | #574e40 / #a9b0a6 |
| `--rule` light / dark | #e2d8c6 / #3b362b | #d5d0c4 / #34322d | #e3d3bd / #3e3329 | #d9d1c1 / #2e2b26 | #767676 / #858585 | #ddd4c6 / #3a332b | #d4d7ce / #3b4740 | #d8ccb2 / #2c3535 |
| `--strong` light / dark | #857a67 / #8d826e | #77736a / #7f7a6f | #8c7a66 / #958270 | #7a7162 / #80786a | #3d3d3d / #b8b8b8 | #85796a / #857967 | #79837a / #7c897f | #7f735c / #728080 |
| `--accent` light / dark | #2b5b49 / #8fd0b2 | #a64700 / #ffa25c | #9a4416 / #f2a57a | #7a5a12 / #d4a95a | #000000 / #ffffff | #72543d / #d8b596 | #42634b / #9ab9a6 | #1f5560 / #9fc6b9 |
| `--on-accent` light / dark | #ffffff / #0d1f17 | #ffffff / #1f0d00 | #ffffff / #2a1206 | #ffffff / #1a1206 | #ffffff / #000000 | #ffffff / #241a10 | #ffffff / #152019 | #ffffff / #0c1a1a |
| `--ok` light / dark | #2b6b43 / #8fd69f | #2f6232 / #8fd19a | #38672c / #a6d78f | #2c5e2e / #9fcf8f | #0b5526 / #8ff0ac | #386b50 / #a5c9ad | #386b50 / #a5c9ad | #2f6232 / #9fd3a0 |
| `--warn` light / dark | #85500a / #e8b15a | #7a4b00 / #e8c06a | #80520c / #eec27a | #8a4a14 / #f2a47a | #633b00 / #ffd47e | #7f5819 / #f0b45a | #8b6122 / #e8c78c | #7d4e00 / #e8c06a |
| `--danger` light / dark | #a3261f / #ff9a92 | #a3261f / #ff9a92 | #b0101c / #ff7b7b | #a3261f / #ff9a92 | #9b0d0d / #ffaaa3 | #a33f38 / #efaaa2 | #a33f38 / #efaaa2 | #a3261f / #ff9a92 |
| `--code` light / dark | #f1eadc / #2d2920 | #e6e2d8 / #292825 | #f0e5d5 / #30271f | #ece6da / #24221e | #ececec / #1e1e1e | #efe8dc / #2c261f | #e8ebe3 / #29312d | #e8dfca / #242c2c |
| `--font-ui` | Hanken Grotesk | IBM Plex Sans | Hanken Grotesk | Instrument Sans | Atkinson Hyperlegible Next | Hanken Grotesk | Source Serif 4 | Familjen Grotesk |
| `--font-display` | Newsreader | ui | Bricolage Grotesque | Instrument Serif | ui | Fraunces | ui | ui |
| `--font-detail` | ui | mono | display | ui | ui | ui | Hanken Grotesk | mono |
| `--fs` | 1.0625rem | .9375rem | 1.0625rem | 1rem | 1.0625rem | 1rem | 1.0625rem | 1rem |
| `--radius` | 16px | 8px | 24px | 6px | 4px | 20px | 12px | 6px |
| `--btn-radius` | 999px | 4px | 999px | 3px | 4px | 12px | 999px | 4px |
| `--gap` | 1.5rem | .9rem | 1.6rem | 1.2rem | 1.4rem | 1.3rem | 1.3rem | 1rem |
| `--label-case` | uppercase | uppercase | none | uppercase | none | none | none | uppercase |
| `--motion` | 1 | 1 | 1 | 1 | 0 | 1 | 1 | 1 |

Pages are generated by `d/build.py` (`python3 d/build.py`); `themes/NAME/` has every page pre-set to one theme. `shoot_d.sh` builds all sixteen variants and writes screenshots to `shots/d/` (kept local, not committed).

### Contrast (computed by `python3 d/contrast.py`, WCAG formula)
Text pairs need 4.5, control borders and focus rings 3. All 384 pairs pass in the sixteen variants.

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
| command | light | body text on page (`text` on `bg`) | 14.7 | 4.5 | pass |
| command | light | text on cards (`text` on `surface`) | 16.4 | 4.5 | pass |
| command | light | text on sidebar (`text` on `side`) | 13.3 | 4.5 | pass |
| command | light | text on code and hover (`text` on `code`) | 13.6 | 4.5 | pass |
| command | light | secondary text on page (`muted` on `bg`) | 6.5 | 4.5 | pass |
| command | light | secondary text on cards (`muted` on `surface`) | 7.3 | 4.5 | pass |
| command | light | secondary text on sidebar (`muted` on `side`) | 5.9 | 4.5 | pass |
| command | light | secondary text on code (`muted` on `code`) | 6.0 | 4.5 | pass |
| command | light | links on page (`accent` on `bg`) | 5.0 | 4.5 | pass |
| command | light | links on sidebar (`accent` on `side`) | 4.5 | 4.5 | pass |
| command | light | links on code (`accent` on `code`) | 4.6 | 4.5 | pass |
| command | light | text on primary button (`on-accent` on `accent`) | 6.0 | 4.5 | pass |
| command | light | count badge text (`bg` on `warn`) | 6.2 | 4.5 | pass |
| command | light | OK chip (`ok` on `surface`) | 6.7 | 4.5 | pass |
| command | light | waiting chip (`warn` on `surface`) | 6.9 | 4.5 | pass |
| command | light | Refuse and danger (`danger` on `surface`) | 6.9 | 4.5 | pass |
| command | light | Refuse on sheet (`danger` on `bg`) | 6.2 | 4.5 | pass |
| command | light | waiting group title (`warn` on `side`) | 5.6 | 4.5 | pass |
| command | light | control border on page (`strong` on `bg`) | 4.0 | 3.0 | pass |
| command | light | control border on cards (`strong` on `surface`) | 4.4 | 3.0 | pass |
| command | light | control border on sidebar (`strong` on `side`) | 3.6 | 3.0 | pass |
| command | light | focus ring on page (`accent` on `bg`) | 5.0 | 3.0 | pass |
| command | light | focus ring on cards (`accent` on `surface`) | 5.6 | 3.0 | pass |
| command | light | focus ring on sidebar (`accent` on `side`) | 4.5 | 3.0 | pass |
| command | dark | body text on page (`text` on `bg`) | 14.9 | 4.5 | pass |
| command | dark | text on cards (`text` on `surface`) | 13.6 | 4.5 | pass |
| command | dark | text on sidebar (`text` on `side`) | 15.4 | 4.5 | pass |
| command | dark | text on code and hover (`text` on `code`) | 12.1 | 4.5 | pass |
| command | dark | secondary text on page (`muted` on `bg`) | 7.4 | 4.5 | pass |
| command | dark | secondary text on cards (`muted` on `surface`) | 6.8 | 4.5 | pass |
| command | dark | secondary text on sidebar (`muted` on `side`) | 7.7 | 4.5 | pass |
| command | dark | secondary text on code (`muted` on `code`) | 6.0 | 4.5 | pass |
| command | dark | links on page (`accent` on `bg`) | 9.2 | 4.5 | pass |
| command | dark | links on sidebar (`accent` on `side`) | 9.5 | 4.5 | pass |
| command | dark | links on code (`accent` on `code`) | 7.4 | 4.5 | pass |
| command | dark | text on primary button (`on-accent` on `accent`) | 9.5 | 4.5 | pass |
| command | dark | count badge text (`bg` on `warn`) | 10.6 | 4.5 | pass |
| command | dark | OK chip (`ok` on `surface`) | 9.3 | 4.5 | pass |
| command | dark | waiting chip (`warn` on `surface`) | 9.7 | 4.5 | pass |
| command | dark | Refuse and danger (`danger` on `surface`) | 8.2 | 4.5 | pass |
| command | dark | Refuse on sheet (`danger` on `bg`) | 8.9 | 4.5 | pass |
| command | dark | waiting group title (`warn` on `side`) | 10.9 | 4.5 | pass |
| command | dark | control border on page (`strong` on `bg`) | 4.3 | 3.0 | pass |
| command | dark | control border on cards (`strong` on `surface`) | 3.9 | 3.0 | pass |
| command | dark | control border on sidebar (`strong` on `side`) | 4.4 | 3.0 | pass |
| command | dark | focus ring on page (`accent` on `bg`) | 9.2 | 3.0 | pass |
| command | dark | focus ring on cards (`accent` on `surface`) | 8.4 | 3.0 | pass |
| command | dark | focus ring on sidebar (`accent` on `side`) | 9.5 | 3.0 | pass |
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
| midnight | light | body text on page (`text` on `bg`) | 16.1 | 4.5 | pass |
| midnight | light | text on cards (`text` on `surface`) | 17.5 | 4.5 | pass |
| midnight | light | text on sidebar (`text` on `side`) | 14.5 | 4.5 | pass |
| midnight | light | text on code and hover (`text` on `code`) | 14.9 | 4.5 | pass |
| midnight | light | secondary text on page (`muted` on `bg`) | 7.6 | 4.5 | pass |
| midnight | light | secondary text on cards (`muted` on `surface`) | 8.2 | 4.5 | pass |
| midnight | light | secondary text on sidebar (`muted` on `side`) | 6.8 | 4.5 | pass |
| midnight | light | secondary text on code (`muted` on `code`) | 7.0 | 4.5 | pass |
| midnight | light | links on page (`accent` on `bg`) | 5.5 | 4.5 | pass |
| midnight | light | links on sidebar (`accent` on `side`) | 5.0 | 4.5 | pass |
| midnight | light | links on code (`accent` on `code`) | 5.1 | 4.5 | pass |
| midnight | light | text on primary button (`on-accent` on `accent`) | 6.4 | 4.5 | pass |
| midnight | light | count badge text (`bg` on `warn`) | 6.0 | 4.5 | pass |
| midnight | light | OK chip (`ok` on `surface`) | 7.2 | 4.5 | pass |
| midnight | light | waiting chip (`warn` on `surface`) | 6.4 | 4.5 | pass |
| midnight | light | Refuse and danger (`danger` on `surface`) | 6.9 | 4.5 | pass |
| midnight | light | Refuse on sheet (`danger` on `bg`) | 6.4 | 4.5 | pass |
| midnight | light | waiting group title (`warn` on `side`) | 5.3 | 4.5 | pass |
| midnight | light | control border on page (`strong` on `bg`) | 4.2 | 3.0 | pass |
| midnight | light | control border on cards (`strong` on `surface`) | 4.5 | 3.0 | pass |
| midnight | light | control border on sidebar (`strong` on `side`) | 3.8 | 3.0 | pass |
| midnight | light | focus ring on page (`accent` on `bg`) | 5.5 | 3.0 | pass |
| midnight | light | focus ring on cards (`accent` on `surface`) | 6.0 | 3.0 | pass |
| midnight | light | focus ring on sidebar (`accent` on `side`) | 5.0 | 3.0 | pass |
| midnight | dark | body text on page (`text` on `bg`) | 15.6 | 4.5 | pass |
| midnight | dark | text on cards (`text` on `surface`) | 14.4 | 4.5 | pass |
| midnight | dark | text on sidebar (`text` on `side`) | 16.3 | 4.5 | pass |
| midnight | dark | text on code and hover (`text` on `code`) | 13.1 | 4.5 | pass |
| midnight | dark | secondary text on page (`muted` on `bg`) | 8.2 | 4.5 | pass |
| midnight | dark | secondary text on cards (`muted` on `surface`) | 7.6 | 4.5 | pass |
| midnight | dark | secondary text on sidebar (`muted` on `side`) | 8.5 | 4.5 | pass |
| midnight | dark | secondary text on code (`muted` on `code`) | 6.9 | 4.5 | pass |
| midnight | dark | links on page (`accent` on `bg`) | 8.6 | 4.5 | pass |
| midnight | dark | links on sidebar (`accent` on `side`) | 9.0 | 4.5 | pass |
| midnight | dark | links on code (`accent` on `code`) | 7.3 | 4.5 | pass |
| midnight | dark | text on primary button (`on-accent` on `accent`) | 8.5 | 4.5 | pass |
| midnight | dark | count badge text (`bg` on `warn`) | 9.3 | 4.5 | pass |
| midnight | dark | OK chip (`ok` on `surface`) | 9.8 | 4.5 | pass |
| midnight | dark | waiting chip (`warn` on `surface`) | 8.6 | 4.5 | pass |
| midnight | dark | Refuse and danger (`danger` on `surface`) | 8.5 | 4.5 | pass |
| midnight | dark | Refuse on sheet (`danger` on `bg`) | 9.2 | 4.5 | pass |
| midnight | dark | waiting group title (`warn` on `side`) | 9.7 | 4.5 | pass |
| midnight | dark | control border on page (`strong` on `bg`) | 4.3 | 3.0 | pass |
| midnight | dark | control border on cards (`strong` on `surface`) | 4.0 | 3.0 | pass |
| midnight | dark | control border on sidebar (`strong` on `side`) | 4.5 | 3.0 | pass |
| midnight | dark | focus ring on page (`accent` on `bg`) | 8.6 | 3.0 | pass |
| midnight | dark | focus ring on cards (`accent` on `surface`) | 8.0 | 3.0 | pass |
| midnight | dark | focus ring on sidebar (`accent` on `side`) | 9.0 | 3.0 | pass |
| clear | light | body text on page (`text` on `bg`) | 21.0 | 4.5 | pass |
| clear | light | text on cards (`text` on `surface`) | 21.0 | 4.5 | pass |
| clear | light | text on sidebar (`text` on `side`) | 18.8 | 4.5 | pass |
| clear | light | text on code and hover (`text` on `code`) | 17.8 | 4.5 | pass |
| clear | light | secondary text on page (`muted` on `bg`) | 11.7 | 4.5 | pass |
| clear | light | secondary text on cards (`muted` on `surface`) | 11.7 | 4.5 | pass |
| clear | light | secondary text on sidebar (`muted` on `side`) | 10.5 | 4.5 | pass |
| clear | light | secondary text on code (`muted` on `code`) | 9.9 | 4.5 | pass |
| clear | light | links on page (`accent` on `bg`) | 21.0 | 4.5 | pass |
| clear | light | links on sidebar (`accent` on `side`) | 18.8 | 4.5 | pass |
| clear | light | links on code (`accent` on `code`) | 17.8 | 4.5 | pass |
| clear | light | text on primary button (`on-accent` on `accent`) | 21.0 | 4.5 | pass |
| clear | light | count badge text (`bg` on `warn`) | 9.7 | 4.5 | pass |
| clear | light | OK chip (`ok` on `surface`) | 9.0 | 4.5 | pass |
| clear | light | waiting chip (`warn` on `surface`) | 9.7 | 4.5 | pass |
| clear | light | Refuse and danger (`danger` on `surface`) | 8.5 | 4.5 | pass |
| clear | light | Refuse on sheet (`danger` on `bg`) | 8.5 | 4.5 | pass |
| clear | light | waiting group title (`warn` on `side`) | 8.7 | 4.5 | pass |
| clear | light | control border on page (`strong` on `bg`) | 10.9 | 3.0 | pass |
| clear | light | control border on cards (`strong` on `surface`) | 10.9 | 3.0 | pass |
| clear | light | control border on sidebar (`strong` on `side`) | 9.7 | 3.0 | pass |
| clear | light | focus ring on page (`accent` on `bg`) | 21.0 | 3.0 | pass |
| clear | light | focus ring on cards (`accent` on `surface`) | 21.0 | 3.0 | pass |
| clear | light | focus ring on sidebar (`accent` on `side`) | 18.8 | 3.0 | pass |
| clear | dark | body text on page (`text` on `bg`) | 21.0 | 4.5 | pass |
| clear | dark | text on cards (`text` on `surface`) | 19.6 | 4.5 | pass |
| clear | dark | text on sidebar (`text` on `side`) | 18.4 | 4.5 | pass |
| clear | dark | text on code and hover (`text` on `code`) | 16.7 | 4.5 | pass |
| clear | dark | secondary text on page (`muted` on `bg`) | 14.4 | 4.5 | pass |
| clear | dark | secondary text on cards (`muted` on `surface`) | 13.5 | 4.5 | pass |
| clear | dark | secondary text on sidebar (`muted` on `side`) | 12.7 | 4.5 | pass |
| clear | dark | secondary text on code (`muted` on `code`) | 11.5 | 4.5 | pass |
| clear | dark | links on page (`accent` on `bg`) | 21.0 | 4.5 | pass |
| clear | dark | links on sidebar (`accent` on `side`) | 18.4 | 4.5 | pass |
| clear | dark | links on code (`accent` on `code`) | 16.7 | 4.5 | pass |
| clear | dark | text on primary button (`on-accent` on `accent`) | 21.0 | 4.5 | pass |
| clear | dark | count badge text (`bg` on `warn`) | 15.0 | 4.5 | pass |
| clear | dark | OK chip (`ok` on `surface`) | 14.2 | 4.5 | pass |
| clear | dark | waiting chip (`warn` on `surface`) | 13.9 | 4.5 | pass |
| clear | dark | Refuse and danger (`danger` on `surface`) | 10.7 | 4.5 | pass |
| clear | dark | Refuse on sheet (`danger` on `bg`) | 11.5 | 4.5 | pass |
| clear | dark | waiting group title (`warn` on `side`) | 13.1 | 4.5 | pass |
| clear | dark | control border on page (`strong` on `bg`) | 10.6 | 3.0 | pass |
| clear | dark | control border on cards (`strong` on `surface`) | 9.9 | 3.0 | pass |
| clear | dark | control border on sidebar (`strong` on `side`) | 9.3 | 3.0 | pass |
| clear | dark | focus ring on page (`accent` on `bg`) | 21.0 | 3.0 | pass |
| clear | dark | focus ring on cards (`accent` on `surface`) | 19.6 | 3.0 | pass |
| clear | dark | focus ring on sidebar (`accent` on `side`) | 18.4 | 3.0 | pass |
| atelier | light | body text on page (`text` on `bg`) | 14.8 | 4.5 | pass |
| atelier | light | text on cards (`text` on `surface`) | 16.3 | 4.5 | pass |
| atelier | light | text on sidebar (`text` on `side`) | 13.4 | 4.5 | pass |
| atelier | light | text on code and hover (`text` on `code`) | 13.7 | 4.5 | pass |
| atelier | light | secondary text on page (`muted` on `bg`) | 6.5 | 4.5 | pass |
| atelier | light | secondary text on cards (`muted` on `surface`) | 7.1 | 4.5 | pass |
| atelier | light | secondary text on sidebar (`muted` on `side`) | 5.9 | 4.5 | pass |
| atelier | light | secondary text on code (`muted` on `code`) | 6.0 | 4.5 | pass |
| atelier | light | links on page (`accent` on `bg`) | 6.1 | 4.5 | pass |
| atelier | light | links on sidebar (`accent` on `side`) | 5.5 | 4.5 | pass |
| atelier | light | links on code (`accent` on `code`) | 5.7 | 4.5 | pass |
| atelier | light | text on primary button (`on-accent` on `accent`) | 6.9 | 4.5 | pass |
| atelier | light | count badge text (`bg` on `warn`) | 5.6 | 4.5 | pass |
| atelier | light | OK chip (`ok` on `surface`) | 6.1 | 4.5 | pass |
| atelier | light | waiting chip (`warn` on `surface`) | 6.2 | 4.5 | pass |
| atelier | light | Refuse and danger (`danger` on `surface`) | 6.2 | 4.5 | pass |
| atelier | light | Refuse on sheet (`danger` on `bg`) | 5.6 | 4.5 | pass |
| atelier | light | waiting group title (`warn` on `side`) | 5.1 | 4.5 | pass |
| atelier | light | control border on page (`strong` on `bg`) | 3.8 | 3.0 | pass |
| atelier | light | control border on cards (`strong` on `surface`) | 4.2 | 3.0 | pass |
| atelier | light | control border on sidebar (`strong` on `side`) | 3.4 | 3.0 | pass |
| atelier | light | focus ring on page (`accent` on `bg`) | 6.1 | 3.0 | pass |
| atelier | light | focus ring on cards (`accent` on `surface`) | 6.7 | 3.0 | pass |
| atelier | light | focus ring on sidebar (`accent` on `side`) | 5.5 | 3.0 | pass |
| atelier | dark | body text on page (`text` on `bg`) | 14.9 | 4.5 | pass |
| atelier | dark | text on cards (`text` on `surface`) | 13.7 | 4.5 | pass |
| atelier | dark | text on sidebar (`text` on `side`) | 15.6 | 4.5 | pass |
| atelier | dark | text on code and hover (`text` on `code`) | 12.4 | 4.5 | pass |
| atelier | dark | secondary text on page (`muted` on `bg`) | 7.8 | 4.5 | pass |
| atelier | dark | secondary text on cards (`muted` on `surface`) | 7.2 | 4.5 | pass |
| atelier | dark | secondary text on sidebar (`muted` on `side`) | 8.1 | 4.5 | pass |
| atelier | dark | secondary text on code (`muted` on `code`) | 6.5 | 4.5 | pass |
| atelier | dark | links on page (`accent` on `bg`) | 9.4 | 4.5 | pass |
| atelier | dark | links on sidebar (`accent` on `side`) | 9.8 | 4.5 | pass |
| atelier | dark | links on code (`accent` on `code`) | 7.8 | 4.5 | pass |
| atelier | dark | text on primary button (`on-accent` on `accent`) | 8.9 | 4.5 | pass |
| atelier | dark | count badge text (`bg` on `warn`) | 9.7 | 4.5 | pass |
| atelier | dark | OK chip (`ok` on `surface`) | 9.1 | 4.5 | pass |
| atelier | dark | waiting chip (`warn` on `surface`) | 9.0 | 4.5 | pass |
| atelier | dark | Refuse and danger (`danger` on `surface`) | 8.6 | 4.5 | pass |
| atelier | dark | Refuse on sheet (`danger` on `bg`) | 9.4 | 4.5 | pass |
| atelier | dark | waiting group title (`warn` on `side`) | 10.2 | 4.5 | pass |
| atelier | dark | control border on page (`strong` on `bg`) | 4.2 | 3.0 | pass |
| atelier | dark | control border on cards (`strong` on `surface`) | 3.9 | 3.0 | pass |
| atelier | dark | control border on sidebar (`strong` on `side`) | 4.4 | 3.0 | pass |
| atelier | dark | focus ring on page (`accent` on `bg`) | 9.4 | 3.0 | pass |
| atelier | dark | focus ring on cards (`accent` on `surface`) | 8.6 | 3.0 | pass |
| atelier | dark | focus ring on sidebar (`accent` on `side`) | 9.8 | 3.0 | pass |
| grove | light | body text on page (`text` on `bg`) | 13.7 | 4.5 | pass |
| grove | light | text on cards (`text` on `surface`) | 14.8 | 4.5 | pass |
| grove | light | text on sidebar (`text` on `side`) | 13.2 | 4.5 | pass |
| grove | light | text on code and hover (`text` on `code`) | 12.7 | 4.5 | pass |
| grove | light | secondary text on page (`muted` on `bg`) | 5.6 | 4.5 | pass |
| grove | light | secondary text on cards (`muted` on `surface`) | 6.0 | 4.5 | pass |
| grove | light | secondary text on sidebar (`muted` on `side`) | 5.4 | 4.5 | pass |
| grove | light | secondary text on code (`muted` on `code`) | 5.2 | 4.5 | pass |
| grove | light | links on page (`accent` on `bg`) | 6.1 | 4.5 | pass |
| grove | light | links on sidebar (`accent` on `side`) | 5.8 | 4.5 | pass |
| grove | light | links on code (`accent` on `code`) | 5.6 | 4.5 | pass |
| grove | light | text on primary button (`on-accent` on `accent`) | 6.7 | 4.5 | pass |
| grove | light | count badge text (`bg` on `warn`) | 4.9 | 4.5 | pass |
| grove | light | OK chip (`ok` on `surface`) | 6.0 | 4.5 | pass |
| grove | light | waiting chip (`warn` on `surface`) | 5.3 | 4.5 | pass |
| grove | light | Refuse and danger (`danger` on `surface`) | 6.1 | 4.5 | pass |
| grove | light | Refuse on sheet (`danger` on `bg`) | 5.7 | 4.5 | pass |
| grove | light | waiting group title (`warn` on `side`) | 4.8 | 4.5 | pass |
| grove | light | control border on page (`strong` on `bg`) | 3.5 | 3.0 | pass |
| grove | light | control border on cards (`strong` on `surface`) | 3.8 | 3.0 | pass |
| grove | light | control border on sidebar (`strong` on `side`) | 3.4 | 3.0 | pass |
| grove | light | focus ring on page (`accent` on `bg`) | 6.1 | 3.0 | pass |
| grove | light | focus ring on cards (`accent` on `surface`) | 6.5 | 3.0 | pass |
| grove | light | focus ring on sidebar (`accent` on `side`) | 5.8 | 3.0 | pass |
| grove | dark | body text on page (`text` on `bg`) | 15.1 | 4.5 | pass |
| grove | dark | text on cards (`text` on `surface`) | 13.3 | 4.5 | pass |
| grove | dark | text on sidebar (`text` on `side`) | 16.0 | 4.5 | pass |
| grove | dark | text on code and hover (`text` on `code`) | 11.7 | 4.5 | pass |
| grove | dark | secondary text on page (`muted` on `bg`) | 8.0 | 4.5 | pass |
| grove | dark | secondary text on cards (`muted` on `surface`) | 7.1 | 4.5 | pass |
| grove | dark | secondary text on sidebar (`muted` on `side`) | 8.5 | 4.5 | pass |
| grove | dark | secondary text on code (`muted` on `code`) | 6.2 | 4.5 | pass |
| grove | dark | links on page (`accent` on `bg`) | 8.1 | 4.5 | pass |
| grove | dark | links on sidebar (`accent` on `side`) | 8.6 | 4.5 | pass |
| grove | dark | links on code (`accent` on `code`) | 6.3 | 4.5 | pass |
| grove | dark | text on primary button (`on-accent` on `accent`) | 7.9 | 4.5 | pass |
| grove | dark | count badge text (`bg` on `warn`) | 10.7 | 4.5 | pass |
| grove | dark | OK chip (`ok` on `surface`) | 8.4 | 4.5 | pass |
| grove | dark | waiting chip (`warn` on `surface`) | 9.4 | 4.5 | pass |
| grove | dark | Refuse and danger (`danger` on `surface`) | 7.9 | 4.5 | pass |
| grove | dark | Refuse on sheet (`danger` on `bg`) | 9.0 | 4.5 | pass |
| grove | dark | waiting group title (`warn` on `side`) | 11.3 | 4.5 | pass |
| grove | dark | control border on page (`strong` on `bg`) | 4.7 | 3.0 | pass |
| grove | dark | control border on cards (`strong` on `surface`) | 4.2 | 3.0 | pass |
| grove | dark | control border on sidebar (`strong` on `side`) | 5.0 | 3.0 | pass |
| grove | dark | focus ring on page (`accent` on `bg`) | 8.1 | 3.0 | pass |
| grove | dark | focus ring on cards (`accent` on `surface`) | 7.2 | 3.0 | pass |
| grove | dark | focus ring on sidebar (`accent` on `side`) | 8.6 | 3.0 | pass |
| signal | light | body text on page (`text` on `bg`) | 14.2 | 4.5 | pass |
| signal | light | text on cards (`text` on `surface`) | 16.4 | 4.5 | pass |
| signal | light | text on sidebar (`text` on `side`) | 12.9 | 4.5 | pass |
| signal | light | text on code and hover (`text` on `code`) | 13.3 | 4.5 | pass |
| signal | light | secondary text on page (`muted` on `bg`) | 6.6 | 4.5 | pass |
| signal | light | secondary text on cards (`muted` on `surface`) | 7.6 | 4.5 | pass |
| signal | light | secondary text on sidebar (`muted` on `side`) | 5.9 | 4.5 | pass |
| signal | light | secondary text on code (`muted` on `code`) | 6.2 | 4.5 | pass |
| signal | light | links on page (`accent` on `bg`) | 6.7 | 4.5 | pass |
| signal | light | links on sidebar (`accent` on `side`) | 6.0 | 4.5 | pass |
| signal | light | links on code (`accent` on `code`) | 6.3 | 4.5 | pass |
| signal | light | text on primary button (`on-accent` on `accent`) | 8.3 | 4.5 | pass |
| signal | light | count badge text (`bg` on `warn`) | 5.7 | 4.5 | pass |
| signal | light | OK chip (`ok` on `surface`) | 6.7 | 4.5 | pass |
| signal | light | waiting chip (`warn` on `surface`) | 6.6 | 4.5 | pass |
| signal | light | Refuse and danger (`danger` on `surface`) | 6.8 | 4.5 | pass |
| signal | light | Refuse on sheet (`danger` on `bg`) | 5.9 | 4.5 | pass |
| signal | light | waiting group title (`warn` on `side`) | 5.2 | 4.5 | pass |
| signal | light | control border on page (`strong` on `bg`) | 3.8 | 3.0 | pass |
| signal | light | control border on cards (`strong` on `surface`) | 4.3 | 3.0 | pass |
| signal | light | control border on sidebar (`strong` on `side`) | 3.4 | 3.0 | pass |
| signal | light | focus ring on page (`accent` on `bg`) | 6.7 | 3.0 | pass |
| signal | light | focus ring on cards (`accent` on `surface`) | 7.7 | 3.0 | pass |
| signal | light | focus ring on sidebar (`accent` on `side`) | 6.0 | 3.0 | pass |
| signal | dark | body text on page (`text` on `bg`) | 13.9 | 4.5 | pass |
| signal | dark | text on cards (`text` on `surface`) | 12.6 | 4.5 | pass |
| signal | dark | text on sidebar (`text` on `side`) | 14.6 | 4.5 | pass |
| signal | dark | text on code and hover (`text` on `code`) | 11.2 | 4.5 | pass |
| signal | dark | secondary text on page (`muted` on `bg`) | 7.9 | 4.5 | pass |
| signal | dark | secondary text on cards (`muted` on `surface`) | 7.2 | 4.5 | pass |
| signal | dark | secondary text on sidebar (`muted` on `side`) | 8.4 | 4.5 | pass |
| signal | dark | secondary text on code (`muted` on `code`) | 6.4 | 4.5 | pass |
| signal | dark | links on page (`accent` on `bg`) | 9.4 | 4.5 | pass |
| signal | dark | links on sidebar (`accent` on `side`) | 10.0 | 4.5 | pass |
| signal | dark | links on code (`accent` on `code`) | 7.6 | 4.5 | pass |
| signal | dark | text on primary button (`on-accent` on `accent`) | 9.5 | 4.5 | pass |
| signal | dark | count badge text (`bg` on `warn`) | 10.2 | 4.5 | pass |
| signal | dark | OK chip (`ok` on `surface`) | 9.4 | 4.5 | pass |
| signal | dark | waiting chip (`warn` on `surface`) | 9.3 | 4.5 | pass |
| signal | dark | Refuse and danger (`danger` on `surface`) | 7.8 | 4.5 | pass |
| signal | dark | Refuse on sheet (`danger` on `bg`) | 8.6 | 4.5 | pass |
| signal | dark | waiting group title (`warn` on `side`) | 10.8 | 4.5 | pass |
| signal | dark | control border on page (`strong` on `bg`) | 4.3 | 3.0 | pass |
| signal | dark | control border on cards (`strong` on `surface`) | 3.9 | 3.0 | pass |
| signal | dark | control border on sidebar (`strong` on `side`) | 4.5 | 3.0 | pass |
| signal | dark | focus ring on page (`accent` on `bg`) | 9.4 | 3.0 | pass |
| signal | dark | focus ring on cards (`accent` on `surface`) | 8.6 | 3.0 | pass |
| signal | dark | focus ring on sidebar (`accent` on `side`) | 10.0 | 3.0 | pass |
