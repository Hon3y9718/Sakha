# AgentOS web interface: design brief

Hand this file to a design agent or designer. It says what to design, what each screen must show,
and the limits the design must respect. Nothing here asks for a feature that does not exist.

## 1. The product in one paragraph
AgentOS is a personal AI assistant that runs on the owner's own computer or server. It does tasks for
them: reads and edits files, runs commands in a sandbox, and (later) uses Gmail, Drive and Calendar.
This web interface is how the **one owner** reaches it from any browser, most often **a phone**. They
send a task, watch it work live, and, above all, **approve or refuse risky actions** (send, delete,
pay, anything public). The assistant must feel like a trusted, capable, calm person who works for you,
not a chatbot toy and not an admin console.

## 2. Who uses it
- One person, the owner. Single user; no accounts, teams or sharing.
- Moments: a quick check from the phone ("what is it doing?"), a careful decision ("is this safe to
  approve?"), sending a task, looking back at what happened, managing paired devices.
- Technical but not a developer at that moment. Plain language beats jargon.

## 3. What the design must achieve
1. **It looks and feels like a real product** with a clear personality: confident, calm, warm,
   precise. Not generic, no "AI slop": no purple gradients, no three-icon-card rows, no emoji,
   no stock robot imagery.
2. **Approvals are the most careful page.** The owner must see exactly what will happen, and feel
   safe saying no. Refusing must be easy and obvious; approving must be deliberate.
3. **Status at a glance:** what is running, what is waiting for me, what finished, what failed.
4. **Works first on a phone** (390px wide), then on a laptop (1280px).
5. Memorable details: a wordmark, a small signature motion, good empty states, microcopy with a voice.

## 3b. Update (owner's decisions): structure and themes
These override anything in section 6 that says otherwise.

**Chat-first shell.** The home page IS the chat. Everything else lives in sidebars and menus, in
one shell with one look. A task is a conversation.
- **Main area:** one conversation column and one message box. Empty state: a short greeting and
  three plain suggestions that fill the box (they do not run).
- **Left sidebar** (collapsible on desktop, a drawer on phone): New task, search, a pinned
  "Waiting for you" group with a count badge (approvals), recent tasks grouped Today, Yesterday,
  Earlier with a small status dot each, and the account row at the bottom.
- **Top bar:** sidebar toggle, task title, model name, a quiet spend indicator ("$0.42 of $1.00
  today"), the theme picker, and a toggle for the details panel.
- **Account menu (popover):** Devices, Status, Logs, Theme, Sign out. Each opens inside the same shell.
- **Details panel (right, optional; a sheet on phone):** tool calls, files touched, tokens and cost,
  Cancel while running.
- **Approvals:** an inline card in the chat when the assistant is blocked, with Review. Review opens
  the two-step sheet (centred on desktop, bottom sheet on phone). Step one: exact action, why, Refuse
  first and focused, "Review to approve". Step two: same action, Refuse still first, focused and the
  Enter default, Approve neutral and never the loudest button. Text from outside the assistant is
  shown in a visibly different plain-text block.
- Sections 6.2 (Home) and 6.3 (Task page) are therefore one screen, the chat, in its states: empty,
  running, waiting for approval, done, failed, cancelled, connection lost. Sections 6.4 to 6.10 are
  panels or pages inside the shell.
- No real person's name is hard-coded in any screen; use "there" or the device's display name.

**Five themes.** The design must work in five themes, each in light and dark (and following the system
setting when none is chosen): Concierge (paper, serif accent, generous), Command (cool grey, mono
details, compact), and three more being designed. A theme changes tokens only: colour, fonts, radius,
density, wordmark style. Layout and the approvals rules never change between themes. Every variant
meets WCAG AA (text 4.5:1; control borders and focus rings 3:1). The theme is chosen by a per-device
setting saved by a plain form POST (no script); all tokens are CSS custom properties under
`[data-theme]` and `[data-mode]`.

The current reference mockups are in `design/mockups/d/` (direction D) on the `web-mockups` branch.

## 4. Hard limits (the build team cannot break these)
- **Output we can use:** plain HTML and CSS. We rebuild it as server-rendered pages. Do **not**
  depend on Tailwind, Alpine, React, a build step, a CDN, web fonts from the internet, or inline
  `<script>` / inline `style=""` / inline event handlers (our security policy blocks them).
- **Fonts:** Inter (variable) is already bundled. Another typeface is fine only if it is free to
  self-host (SIL OFL or similar) and you supply the files.
- **Motion:** CSS transitions and keyframes are fine. Respect `prefers-reduced-motion`. A small JS
  animation library (Motion) may be used on the live task page only, never on approvals pages.
- **Colour:** follow the system light or dark setting; supply both. All text pairs at least 4.5:1,
  control borders and focus rings at least 3:1. Never use colour alone to carry meaning (always a word
  or icon too).
- **Accessibility:** keyboard-only use, visible focus, labelled fields, touch targets at least 44px,
  screen-reader order matches visual order.
- **Untrusted text:** anything written by a model, a tool, an email or a file is shown as **plain
  text**, never styled as part of the interface, never as a button or link, and never allowed to look
  like AgentOS's own approval wording. Design a clear visual difference between "AgentOS says" and
  "the assistant/tool wrote this".
- **No new features.** Design only what is listed here. If you think something is missing, say so
  in a note; do not add it to the screens.
- **No secrets on screen.** No API keys, tokens or codes are ever shown after they are created
  (a pairing code is typed in, once).

## 5. Existing foundation (you may replace it)
Colours, type and spacing tokens today (`DESIGN.md`): cool neutral surfaces, one blue accent, red only
for refusal and danger, 6px radius, no shadows, a 48rem single column, Inter. The current look is
plain and is being **replaced**; keep only what you want. Class names do not matter; deliver tokens as
CSS custom properties.

## 6. Screens to design
(Read section 3b first: the structure there overrides the page-by-page layout below.)
For each: desktop 1280, phone 390, light and dark, and the listed states.

### 6.1 Sign in (pairing)
- Purpose: pair this browser with the server using a one-time code the owner creates on their server
  (`agentos devices add <name> --kind device`). The code is typed here once.
- Shows: wordmark, one short sentence of what this is, a field for the code, a field for the device
  name (optional), a button, and one line explaining where the code comes from.
- States: empty, wrong or expired code (plain message, no hints about which), too many tries (wait
  message), success (goes to home).

### 6.2 Home: send a task
- Purpose: tell the assistant what to do, and see what is happening now.
- Shows: a large, friendly message box (multi-line) with a Send button; below it **now** (running
  tasks, each with a short title, a status badge and elapsed time), **waiting for you** (tasks blocked on
  an approval, most prominent), and **recent** (last 5 finished tasks with outcome).
- States: first visit (empty, welcoming, 3 example requests as plain text suggestions the owner can
  click to fill the box; they do not run), something waiting (a clear call to action to the approval),
  server busy or spend limit reached (plain message: "Daily spend limit reached; resets at 00:00 UTC").
- Navigation (top or bottom on phone): Home, Approvals (with a count badge), History, Devices, Status.

### 6.3 Task page (live transcript)
- Purpose: watch a task as it happens, and read it afterwards.
- Shows: title (the request), status badge, started time, model name, tokens and cost so far, a
  **Cancel** button while running. Below: the transcript in order:
  - the owner's request,
  - assistant text (plain reading text, no box),
  - **tool calls** as compact rows: tool name, short argument summary, result size, outcome badge
    (ran, asked, refused, failed), expandable to the full text (monospace, wrapped, never cut off),
  - **approval events**: "Asked you to approve: <short action>" with who answered (this browser, the
    terminal, a phone) and when,
  - the final reply, visually distinct as the answer.
- Live: new entries appear at the bottom with a gentle entrance; a quiet "working..." indicator while
  running. A finished transcript keeps the request, tool calls, approvals and final reply.
- States: running, waiting for approval (banner linking to the approval), done, failed (plain reason),
  cancelled, connection lost (the page says it stopped following and offers Reload).

### 6.4 Approvals list
- Shows each waiting request: short action summary, which task it belongs to, how long ago, a Review
  button. Empty state: calm "Nothing is waiting for you."
- Also lists the last few answered ones (approved or refused, by whom).

### 6.5 Approval: step one (review)
- Purpose: let the owner read what is being asked **before** any approve control appears.
- Shows: a prominent headline in AgentOS's own voice ("The assistant wants to run a command"),
  the **exact action** in a wrapping monospace block that is never clipped (the command, the file path
  and change, the recipient and body), **why it was asked** (a risk label and a one-line reason such as
  "Deletes files" or "Needs network access"), which task and agent, and the time.
- Buttons: **Refuse** first, focused on load, clear and strong; **Review to approve** second, quieter.
- Untrusted content inside the action is shown plain and marked as "text from the task".

### 6.6 Approval: step two (confirm)
- Shows the exact action again, same block, and one line: "Approving lets this run once."
- Buttons: **Refuse** (still first, still focused, still the default for Enter) and **Approve**
  (outlined or neutral, never the loudest button on the page, never the page's only accent button).
- States after answering: back to the approvals list with a short fixed notice ("Refused." or
  "Approved. It is running."); "Already answered on your phone" when another device answered first.

### 6.7 Sign out confirmation
- A small confirm page: what signing out does (this browser is revoked and needs a new code), a Cancel
  button focused, and a Sign out button.

### 6.8 Devices
- Table or cards: device name, kind (this browser, desktop, phone), last seen, "this browser" marker,
  Revoke button with a confirm step. A note that new devices are added from the server's command line.
- States: only this device, many devices, a revoke in progress.

### 6.9 Status
- Server health in plain words: running, version, uptime, tasks today, spend today versus the daily
  limit (a simple bar), model in use, which connectors and folders are enabled (names only), and
  warnings (for example "spend limit nearly reached").

### 6.10 History
- A list of past tasks: title, date, outcome badge, cost, duration, device it came from. Search by text
  and filter by outcome. Click opens the task page. Empty and no-results states.
- Logs page: a plain, monospace, filterable list of recent log lines for the owner's debugging.

### 6.11 Error and empty pages
- Not found, not allowed, server unreachable, session expired (go to sign in). Friendly, short, one
  next step each.

### 6.12 Install as a window
- App icon (192 and 512 px, and an Apple touch icon) and a short name. The same wordmark, simplified.

## 7. Content the screens will show (real fields)
- Task: short title, full request, status (running, waiting for approval, done, failed, cancelled),
  started and finished times, model, tokens in and out, cost, device it came from.
- Tool call: tool name (read file, write file, edit file, search, shell, and later connector tools),
  argument summary, result size, outcome, risk label.
- Approval: id, task, action text, risk label and reason, requested time, answered by (device name and
  channel: terminal, desktop, phone, browser), answer, time.
- Device: name, kind, created, last seen, is-this-browser.
- Status: version, uptime, tasks today, spend today and limit, model, enabled connectors, warnings.

## 8. Voice and microcopy
Warm, plain, short, first person for the assistant ("I'll read the file first"), second person for the
owner. Calm when something goes wrong ("That didn't work. Nothing was changed."). Never cute about risk.
Never claim certainty the system does not have. No exclamation marks near approvals. Example lines to
write in the same voice: first-run welcome, empty approvals, spend limit reached, session expired,
connection lost, task cancelled.

## 9. Motion
Small and purposeful: a gentle entrance for new transcript entries, a soft pulse on the "working"
indicator, a clear focus ring. Approvals pages are still: no animation that could move a button under a
finger. Provide the reduced-motion version.

## 10. What to deliver back
1. **One HTML + CSS file set per screen above**, at 1280 and 390, light and dark, with the listed
   states (a state picker page or separate files).
2. **A tokens file**: colours, type scale, spacing, radius, shadows (if any), motion durations, as CSS
   custom properties, light and dark.
3. A **component sheet**: buttons (all states), badges, form fields, entries, tool rows, notices,
   navigation, tables or cards.
4. **Logo and icon** as SVG (wordmark, a square mark, and the install icons).
5. A short **design notes** file: the idea behind the look in five lines, the fonts and where their
   licences are, and anything you could not fit inside the limits in section 4.
6. Screenshots of every screen for review.

Anything that needs a script, a framework, a CDN or inline style should be flagged, not delivered as
the main design.
