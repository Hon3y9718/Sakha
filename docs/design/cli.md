# CLI

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

**Status: v7, 2026-12-22. Phase 1 (the spike) is done and the look is confirmed; the rest is proposal, for debate. Nothing here is built or approved.** It replaces
the thin CLI sketched in docs/PLAN.md (items 19-21) with an interactive terminal app that
looks and feels like Claude Code, built around AgentOS's own features: one main agent you talk
to, other agents you can watch, and approvals that always come from you.

## Decisions so far (user answers, 2026-12-22)

- Screen: agents panel on the left, one approval queue. Yes.
- Streaming is part of the first release (the UI is built first, streaming lands before it is
  used daily). Yes.
- `!` runs your command through the sandboxed shell tool, your typing counting as approval. Yes.
- `@` completes files and agent names, and later connectors and standing orders. Yes.
- A denial can carry a comment to the model. Yes (small change to the approval interface).
- A "plan first" switch comes eventually. Yes. No permission modes.
- Stack: Textual, judged by a spike against Claude Code's behaviour, with prompt_toolkit +
  Rich as the fallback. Yes. **Confirmed by the spike (2026-12-22): Textual it is, and you
  said the restyled spike looks good.**
- Skills: run as `/<skill> your prompt`; found in `~/.agentos/skills/`, the bundled ones and
  extra folders you list, never a project folder automatically; `allowed-tools` never skips
  an approval; **installable from a folder, a `.zip`, a git repository or a web address in
  the first version**; **the agent can choose and load skills itself, in the first version,
  and this is a core feature**.
- Generic git hosts (sandboxed `git clone`) come right after the first skills version, which
  makes them easier to test. Skill text is handed to the model as instructions (you reviewed
  it, and it is hash-checked on every load). The catalogue budget is set in `config.toml`. The
  skill header is read with PyYAML (safe loading only).
- **Token cost is yours to control:** you can uninstall skills, or keep only a handful enabled
  or active for a session, so the agent's catalogue stays small (new section below).
- New skills are enabled on install by default (the install screen shows the cost and asks).
  Token numbers in the menu are estimates and are labelled "estimate" wherever they appear
  (about four characters per token). The enabled set is global, with `/skills use` for a
  session. The menu can rank skills by how often the agent loaded them, from a counter in the
  audit log.
- **Important, planned: the agent can propose a new skill** from a routine you keep repeating;
  you review and install it like any other (section below).

## Goal

Typing `agentos` opens a full-screen terminal app: the conversation scrolls above, an input
box stays at the bottom, replies stream in as they are written, and a menu lets you switch
between the main agent and the others to see what each is doing. `/`, `@` and `!` start
commands, mentions and shell commands.

## What Claude Code does (from its docs, read 2026-12-22)

Multi-line input (`\` + Enter works in every terminal; Option/Alt+Enter, Ctrl+J); per-folder
history; `/` command menu; `@` file paths; `!` shell mode; Ctrl+R history search; Ctrl+C
interrupts, then clears the input, then exits; Ctrl+D exits on a second press; Esc interrupts
or declines; Enter while it works queues the message; Ctrl+O transcript with full tool
detail; Ctrl+B sends a command to the background; permission prompts show the exact action
(Yes/No, Tab to add a comment); a status bar shows the mode. It is a Node app, so we copy
behaviour, not code.

## Which of its modes do we need? None of the permission modes.

Claude Code's Shift+Tab cycles manual, accept-edits, plan, auto, don't-ask and bypass. Those
trade safety for speed. AgentOS invariant 2 says risky actions always need your approval and
standing orders do not bypass it, so accept-edits, auto, don't-ask and bypass are **not
built**. There is no mode switcher. What remains is:
- `/`, `@` and `!` are input prefixes for one message, not modes.
- `development` and `production` is a config setting (item 18), shown in the status line.
- A "plan first" switch (the agent proposes steps and waits for your go) is a feature we may
  add later; it does not weaken a safety rule. Not in the first versions.

## Stack: Textual (changed from v1 of this proposal)

My first proposal was prompt_toolkit + Rich in a scrolling terminal. That fits a single chat.
Your requirements (an input box pinned at the bottom, streaming replies, an agent switcher,
live activity of other agents) need panes that update independently, which is what Textual is
for.

| | prompt_toolkit + Rich | **Textual** (recommended) |
|---|---|---|
| Layout | one scrolling stream plus a prompt | real widgets: transcript, input box, side panel, modals, tabs |
| Streaming | Rich `Live` redraws | `Markdown.get_stream` / `append` (verified in 8.2.8); docs warn about roughly 20 updates a second, so chunks are batched |
| Multi-line input | custom key bindings | `TextArea` (multi-line, selection, copy) |
| Several agents at once | hand-built | each agent view is a widget; panels update on their own |
| Testing | pipe input, string output | `App.run_test()` and `Pilot` drive the real app headless (verified) |
| Windows/Linux | works | works (Toad, below, lacks native Windows because of its own shell, not Textual) |
| Packages | prompt_toolkit is new | `textual` and `rich` are already in the lock as dev tools of mutmut; the rest (markdown-it-py, mdit-py-plugins, platformdirs, pygments) too; all permissive |
| Cost | | takes over the screen (alternate screen); mouse text selection needs the app's own selection; scrollback after exit needs us to print a summary |

**Does Claude Code use the same?** No. Community write-ups of its code (not Anthropic docs, so
secondhand) say it is TypeScript on Node, using a modified fork of
[Ink](https://github.com/vadimdemedes/ink), which is React for terminals with its own layout
engine and screen diff. No Python library is the same; Textual is the closest in spirit:
declarative widgets, partial redraws, an input box and panes. Whether Textual can match
Claude Code's feel is exactly what the spike in phase 1 tests (Shift+Enter, copy and paste,
smooth streaming, a modal approval, switching views). If it falls short, the fallback is
prompt_toolkit + Rich, which gives up the side panel and live views of other agents.

Precedent: [Toad](https://simonwillison.net/2025/Jul/23/announcing-toad/), a Claude Code-style
agent UI by Textual's author, and LangChain's deep-agents CLI both use Textual. Textual also has
an `inline` mode (no alternate screen) if we ever want a lighter variant. Not verified yet:
Shift+Enter handling across terminals, selection and clipboard behaviour in each terminal, and
streaming smoothness with long replies; a small spike (a day's work) settles these before the
design is final.

## The spike, and what it settled (phase 1, 2026-12-22)

Two throwaway versions in the scratch folder (not in the repo).

- **v1 passed 28 behaviour checks and was visibly broken.** Only the agents list was on screen;
  the checks read widget state and never looked at the drawing. That is why every UI phase now
  renders screenshots and looks at them (see Testing).
- **v2 is the confirmed look** (below). On a real terminal (macOS Terminal, 237x60) it looked
  right to you.
- **Proven with simulated keys:** Enter sends; `\`+Enter, Ctrl+J, Shift+Enter and Alt+Enter add
  a line; the box grows to about eight lines; Up/Down history; `/` menu with Tab; Ctrl+C
  interrupts, then clears, then exits; Ctrl+D needs two presses; typing works while a long
  reply streams (worst event-loop pause 44 ms); a multi-line paste arrives intact and is not
  sent; mouse selection of transcript text works; resize works; the agents panel toggles and
  switches views while another agent keeps streaming; every approval path.
- **Not yet verified on real terminals** (settled in phase 4, with you at the keyboard):
  whether Shift+Enter and Option+Enter reach the app in your terminal, and how to copy
  selected text (Ctrl+C is "interrupt", so copy needs another key or the terminal's own
  selection).
- **Found by looking, not by tests:** on your terminal the approval pointer sat on "Yes" although
  the code set "No". Fixed as a rule: Enter alone never approves (Safety rule 3).

## The look (confirmed)

Matches Claude Code's classic layout, using the terminal's own colours (Textual `ansi_color`)
and one accent, orange `#d97757`:

- **Welcome box** at the top: orange rounded border, `✻ Welcome to AgentOS!`, dim hints and the
  working folder.
- **Your messages:** a dim `>` then the text.
- **Agent replies:** an orange `●` bullet, then markdown (headings bold, bullets plain, code
  fences with a dim left bar and syntax colours, inline code in orange). No scrollbar.
- **Tool calls:** `● name(argument)` with the name bold and the argument dim, then a dim
  `  ⎿  result` line.
- **Working line:** `✻ Working… (12s · esc to interrupt)`, orange, with the glyph animating,
  only while a task runs.
- **Input box:** a rounded dim border (brighter while focused), a `>` prefix, a grey
  placeholder (`Try "summarise the files in ~/work"`), growing to eight lines.
- **Slash menu:** under the input box, one command per line with a dim description, the
  highlighted one in orange.
- **Hint line** under the box: dim `? for shortcuts` on the left; on the right
  `development · 2 agents running · 1 needs you · ctrl+a agents`.
- **Agents panel:** hidden by default (the default screen is the plain single chat); `Ctrl+A`
  shows a slim left list, each row a coloured dot (orange running, yellow waiting for you,
  green done, dim idle), the name and the state.
- **Approval dialog:** replaces the input area at the bottom: orange rounded border, a bold
  title (the tool, such as "Shell command"), `<agent> wants to:`, the escaped action,
  `Do you want to proceed?`, then `1. Yes` and `2. No, and tell AgentOS what to do differently
  (esc)` with a `❯` pointer on the current row. The pointer starts on "No".

## The screen

```
+- AgentOS ---------------------------------------------- main - claude-sonnet-5-5 ----+
| Agents          |  main                                                              |
|  * main    idle |  you: summarise the files in ~/work                                |
|  o research run |  > list_dir ~/work                      3 entries                  |
|  ! inbox   ask  |  > read_file notes.txt                  1.2 KB                     |
|                 |  The folder holds ...  (streams in as it is written)               |
|                 |                                                                    |
+-----------------+--------------------------------------------------------------------+
| > type a message.  /  commands   @  files and agents   !  shell                       |
| development - 2 agents running - 1 needs your approval          Esc interrupt  ? help |
+--------------------------------------------------------------------------------------+
```

- **Transcript** (centre): the selected agent's conversation: your messages, streamed
  replies as markdown, one compact line per tool call (Enter or Ctrl+O expands the full
  input and output), and any approval asked.
- **Input box** (bottom): multi-line, grows up to about eight lines, then scrolls.
- **Agents panel** (left, toggled with a key or `/agents`): every agent session with a status
  dot: idle, running, waiting for you, done, failed. Up/Down and Enter switch the view. The
  main agent is always first; you type to the main agent only.
- **Footer:** mode, how many agents run, how many need you, key hints.
- **Approvals** from any agent open one modal in a single queue, labelled with the agent's
  name: the exact action, escaped; `y` approves, anything else denies. Invariant 8 holds: the
  answer can only come from this keyboard.

## Other agents: what exists and what the UI must handle

Step 1 has one agent. The UI is built for several from the start, so later steps only add
entries to the panel. The kinds that will appear:
- **Delegated agents** the main agent starts for a sub-task (agents and delegation).
- **Standing-order runs** (step 3): scheduled tasks, shown as their own agents with the
  order's name.
- **Connector work** (Gmail, Drive, Calendar) as a tool inside an agent, not a separate agent.
- **Coding agents** (Claude Code, Codex: step 7): shown as agents; their approval requests
  arrive in the same queue.
- **API and MCP callers** (steps 4 and 6): their tasks appear read-only, marked with the
  caller.

For the UI to show them, core gains two small things, planned with the delegation work and
not built now: a task's parent and agent name, and the `Reporter` events below carrying the
task id so the UI can route each event to the right view.

## The agent tells the UI what it is doing (built, item 19b)

Today the loop returns a final status and writes audit records. It gains a `Reporter`: a
callable that receives events (model call started, text chunk, tool call, tool result,
approval asked, task finished), each tagged with the task and agent. The UI renders them.
Tests use a recording reporter. The audit log stays the source of truth; the UI never reads
anything the log does not also have.

## Input

- **Enter** sends; **`\` + Enter**, **Ctrl+J** and **Shift+Enter** (where the terminal
  reports it) add a line. Paste keeps its newlines. Invisible characters are removed on
  send, with a notice.
- **Up/Down** at the first or last line move through history, saved per folder in
  `~/.agentos/` (mode 0600). **Ctrl+R** searches it.
- **Esc** interrupts the running task; **Ctrl+C** interrupts, then clears the input, then a
  second press exits; **Ctrl+D** exits on a second press.
- **`/`** opens the command menu (filter as you type; Tab or Enter picks):
  `/help /agents /clear /status /keys /audit /tasks /model /config /exit`, and later
  `/resume /orders /connect /usage`. Each command is one small function in a registry.
- **`@`** completes: files and folders inside your allowed folders (inserts the path as text;
  the model reads it with `read_file`, nothing is attached silently), and agent names (the
  message goes to that agent instead of the main one, once multiple agents exist).
- **`!`** runs a shell command you type. It goes through the same sandboxed shell tool
  (README rule 5: never unsandboxed) and is logged as a command you gave. You typed it, so
  there is no second prompt; the output is shown, and you choose whether the agent sees it.
  Not in the first version (see questions).
- A message sent while the agent works is queued and shown in grey (second tier).

## Streaming

Replies appear as the model writes them. This needs, in this order: streaming in the
`HttpTransport`; streaming in the OpenAI-compatible, Gemini and Anthropic adapters (server-
sent events, each provider differently, tool calls arrive in pieces); the loop passing chunks
to the `Reporter`; and the UI batching chunks into the markdown widget. **Secret safety is
the hard part:** the redactor finds whole secrets, so a key split across two chunks would be
shown. The streaming path holds back a short tail of text until it cannot be the start of a
secret, and redacts across chunk edges (tested with keys split at every position). Until that
is done the UI renders whole replies through the same code path, so the UI work does not wait
for it.

## Skills: `/<skill> your prompt`, and skills the agent picks itself

A skill is a folder with a `SKILL.md` (YAML header, then instructions) that teaches the agent
a job: "review this contract", "write the weekly report". AgentOS uses the Agent Skills
format ([agentskills.io](https://agentskills.io), the open standard Claude Code also
follows), so an existing skill can be reused unchanged. Skills are central here: they are how
you teach AgentOS your own routines without code.

### Using one

**You:** type `/<name>` followed by your prompt. The skill's instructions and your prompt go
to the main agent as one message; `$ARGUMENTS` in the skill is replaced by your text (if the
skill has no placeholder, your text is appended as `ARGUMENTS: ...`). The transcript shows what
you typed and a collapsed "skill: name" block you can open to see the exact instructions that
were sent. The `/` menu lists skills next to the built-in commands, with their descriptions
and argument hints; a built-in command always wins a name clash.

**The agent, by itself:** every request carries a short catalogue of the installed skills (name
and description, each capped, the whole list capped, so it costs little). When a request
matches one, the agent calls a `use_skill` tool to load it, the way Claude Code does, then
follows it. Loading is read-only, so it needs no approval; what the skill then asks the agent
to do goes through the permission gate as always. `disable-model-invocation: true` keeps a
skill for you only; `user-invocable: false` keeps it for the agent only. Supporting files in
the skill folder (reference notes, templates) are loaded on request through the same tool, so
the agent only reads what it needs.

**How much a skill is trusted.** A skill you installed was reviewed by you and is hash-checked
every time it loads, so its instructions are handed to the model as instructions, in a block
marked with the skill's name and hash. They are not wrapped as untrusted tool output the way a
web page or command output is. They still cannot approve anything or widen what the agent may
do (below). Whatever a skill's scripts print is untrusted output as usual.

### Installing one

`/skills` opens a menu: installed skills, view, enable or disable, update, remove, install.
`/skills install <source>` accepts:
- a local folder or `.zip`;
- a **git repository** address, such as `https://github.com/owner/repo`, optionally with a
  branch, tag or sub-folder (`.../tree/main/skills/report`);
- a **web address** of a `.zip` or `.tar.gz`, or of a single `SKILL.md`.

Install is a review, never a silent copy:
1. **Network first, with your say-so.** For a web or git source AgentOS first says which host
   it will contact (this is the "network call to a new host" you approve) and waits for a yes.
   HTTPS only; no credentials are sent; at most 5 MiB is downloaded; a redirect to another
   host is shown and needs a yes. For a git address, the branch or tag is resolved to one
   exact commit and that commit is what is installed and recorded, so "update" is a visible
   step and a repository cannot change under you.
2. **The download is checked** before anything is kept: valid name, at most 100 files and 1 MiB
   unpacked, no symlinks, no paths that leave the folder (zip-slip and tar-slip are refused),
   no device or special files.
3. **A review screen** shows the name, description, source host and commit, what tools it says
   it uses, every file (scripts marked) and the content hash. You approve or cancel; only you
   can.
4. It is copied to `~/.agentos/skills/<name>/` (private permissions) and recorded in
   `skills.lock` with source, commit and hash. Install, update and removal are audited as your
   actions. A file that changes after install disables the skill until you review it again.

How a git address is fetched: for GitHub, GitLab and similar hosts that serve a repository
archive over HTTPS, AgentOS downloads that archive itself (no `git` program, no hooks, no
filters, nothing runs). For any other git host it runs `git clone --depth 1` inside the same
sandbox as the shell tool, with only that host allowed. That second path is a later step if you
would rather not wait for it; the archive path covers the common hosts first.

### Keeping the token cost low

Every enabled skill puts its name and description in the catalogue sent with **every**
request, and a loaded skill's body is sent again until the conversation ends, so a large
library costs real money. Three levels keep it under your control:

1. **Installed** means it is on disk. It costs nothing.
2. **Enabled** means the agent may see it. Only enabled skills are in the catalogue. You
   choose at install ("enable now? it adds about N tokens to every request"), and toggle later
   in the `/skills` menu or with `/skills enable <name>` and `/skills disable <name>`.
   **Uninstalling** (`/skills remove <name>`, with a confirmation) deletes the folder and the
   lock entry and is audited.
3. **Active for this session** is a temporary short list: `/skills use a b c` makes only those
   skills visible until `/skills reset` or you quit, without changing what is enabled. Handy
   for "today I only need the report skill".

The `/skills` menu shows, for each skill, what it costs: about N tokens in the catalogue on
every request, and about M tokens when loaded. When more than a handful are enabled
(`warn_above`, default 10), the footer says "12 skills enabled, about 900 tokens on every
request. `/skills` to trim." If the enabled skills do not fit the catalogue budget, the extra
ones are left out of the catalogue and the UI says which, so nothing is cut silently.

Settings (`config.toml`, all with these defaults):

```toml
[skills]
folders = []                 # extra folders to look for skills in
only = []                    # if not empty, ONLY these skills are ever offered (overrides enabled)
catalogue_chars = 4000       # whole catalogue
description_chars = 250      # each description
warn_above = 10              # warn when more skills than this are enabled
```

Whether a skill is enabled is state, not a setting, so it lives in `~/.agentos/skills.lock`
and is changed from the menu; `only` is the config override for people who want it fixed.
Later, for large libraries, a `search_skills` tool would let the agent look skills up by
keyword instead of carrying a catalogue (not in the first version).

### Skills the agent proposes (important, planned, not in the first version)

When you keep asking for the same routine ("every Monday I ask you to summarise the week's
mail in this format"), AgentOS can offer to turn it into a skill, and you can ask for one
directly: "make a skill from what we just did." The agent drafts a `SKILL.md` with a
`propose_skill` tool. The draft goes to a drafts folder, inert and invisible to the agent's
catalogue. You then see it in the same review screen as any install, can edit it, and approve
it; only your approval installs and enables it. The agent can never install, enable or edit an
installed skill itself, so a skill can only come from you or be approved by you.

### What AgentOS honours from a skill, and what it never does

A skill is third-party text, so it can only narrow what the agent may do, never widen it:
- Used: `name`, `description`, `when_to_use`, `argument-hint`, `arguments`,
  `disable-model-invocation`, `user-invocable`, `disallowed-tools` (removes tools while the
  skill runs), `license`, `metadata`.
- `allowed-tools` **never pre-approves anything.** Claude Code uses it to skip prompts;
  invariant 2 forbids that, so here it is shown at install as "this skill expects these
  tools" and has no effect on approval.
- `` !`command` `` injection (running a command while the skill loads) is **not supported**:
  it would run a command without your approval. A skill that needs command output tells the
  agent to run it, and the shell tool asks you as always.
- Bundled scripts run only through the sandboxed shell tool, one approval each; the skill
  folder is made readable (not writable) inside the sandbox for that run.
- `hooks`, `model`, `effort`, `paths` and similar fields are ignored.
- `context: fork` (run the skill as a separate sub-agent) is supported once delegation exists.

### Where skills are found

`~/.agentos/skills/`, the skills that ship with AgentOS, and extra folders you list in
`config.toml` (`[skills] folders`, see "Keeping the token cost low"). Not the current project's folder: a downloaded repository
could otherwise carry instructions that steer your agent.

### Parts this needs

A new `agentos.skills` package: the `SKILL.md` parser (YAML header, read with the `PyYAML`
package, MIT, safe loading only; adding it is confirmed when this is planned), the installer
(download, safe unpack, review data, lock file), the catalogue builder and the `use_skill`
tool. The loop is unchanged; `use_skill` is an ordinary tool, and the catalogue goes into the
system prompt.

## Safety rules for the UI (every phase)

1. Approvals come only from the real terminal; with no terminal the answer is deny. A pipe, a
   script, another agent or the model can never answer a prompt.
2. Everything from outside is shown inert (the approval text most of all). The same one
   function writes out every character that could hide something: a backslash as `\\`, a
   newline, carriage return and tab as `\n`, `\r`, `\t`, and every other control, invisible,
   bidirectional, private-use, unassigned or space-like character as `\u{XXXX}`, so
   `ls` + newline + `rm -rf ~` reads as one line, `ls\nrm -rf ~`, and two different texts can
   never look the same. (The spike showed a newline as a real line break for readability. The
   approved rule, CLI 6, is the visible `\n`, and that is what gets built.) Everything else
   in this rule: model text, tool output and file names have control
   characters and terminal escape sequences removed before display; markup in them is not
   interpreted; markdown links show their address and are never opened by the app.
3. The approval text is built by AgentOS from the real arguments, never from model prose.
   **Enter alone never approves.** Only the `1` or `y` key approves, or Enter after you moved
   the pointer onto "Yes" yourself. The first spike showed the pointer on "Yes" on a real
   terminal although the code set it to "No", so a safety default may not depend on where a
   highlight happens to sit.
4. Secrets are never echoed. The key prompt uses hidden input and is not in history. Anything
   typed into the chat goes to the history file and the audit log, which only know registered
   secrets, so the history file is 0600 and `/help` says not to paste keys into the chat.
5. No command or key weakens a safety setting. There is no bypass.
6. Other agents' activity is shown, not trusted: it comes from the same event stream and is
   escaped the same way.

## Phases (each its own plan, tests first, one commit per item)

1. **Spike**: done (above). Textual confirmed.
2. **Terminal approver** (TODO item 19): the escaped, full-length approval text, the `y`/`yes`
   rule and the denial comment, as a pure function plus the modal.
3. **Core `Reporter`** in the loop, with tests (TODO item 19b).
4. **App shell** (TODO items 20, 20a and 20a2): layout, input box, history, slash menu with `/help /exit /clear /status
   /keys /audit /tasks`, transcript with tool lines, status footer, Ctrl+C/Esc/Ctrl+D rules,
   wiring (config, database, keys, model, tools, gate), and `agentos run "..."` for one task
   (TODO item 20). Works with whole replies.
5. **Streaming** end to end with the redaction guarantee. **The first release is phases 1-5.**
6. **Skills**, in three parts: (a) the parser, the `/skill` menu and `/<skill> prompt`, local
   install and the lock file; (b) git and web install with the network approval and commit
   pinning; (c) the catalogue and `use_skill`, so the agent picks skills itself.
7. **Agents panel and approval queue**, with one agent today; a test double adds more.
8. **`@` completion, queued messages, Ctrl+O transcript, `!` shell, Ctrl+R.**
9. The blocked-domain approval (plan item 21, built), then standing orders, delegation, a "plan
   first" switch, `context: fork` skills and the rest as those steps arrive.

Skills sit before the agents panel because they matter to the single-agent chat from day one,
while the panel only shows its value once there is more than one agent.

## Testing

- **Look at it.** Every UI phase renders screenshots of its main states (Textual's
  `export_screenshot`, turned into an image with macOS `qlmanage`) and they are viewed before the
  phase is called done. The first spike passed 28 behaviour checks while its layout was broken
  (only the agents list was on screen), because those checks read widget state and never looked
  at what was drawn. Behaviour tests alone are not enough for a UI.

- `Pilot` drives the real app headless: type, press keys, assert what is on screen and what
  was sent. No real model: the scripted model drives the loop.
- Pure functions (escaping, command parsing, completers, event rendering) get unit tests;
  escaping gets hypothesis tests over arbitrary text with bidi and control characters.
- Streaming gets a test for every split position of a secret across chunks.
- A few end-to-end tests run the real command in a pseudo-terminal (`-m live`).

## Risks

- **Streaming and secrets** (above).
- **Scope.** Claude Code has years of polish. The phases keep a usable chat early and add the
  rest in order.
- **Textual specifics** the spike settles: terminals that do not report Shift+Enter, mouse
  selection, how the screen is restored on exit.
- **A bigger dependency.** `textual` becomes a runtime package (MIT). Its dependencies are
  small, permissive and already in the lock.
- **The agent-list design leans on later steps** (delegation, standing orders). Building the
  panel and event routing now, with one agent, is cheap; getting the shape wrong would not be.

## Open

Nothing about the design is open. To start building, the phases above need your approval as
the plan; they replace plan items 19-21 (the CLI approver, the REPL and the blocked-domain
approval), which would be rewritten in `docs/PLAN.md` and `docs/TODO.md` from this document,
one phase at a time, each with its own criteria, tests first, and one commit.

## What building the screen taught us (item 20a2)

- `query_one` searches the screen on top, so code that updates the chat while a dialog is open
  must hold its widgets directly.
- A `Screen { ... }` rule in the app's CSS also styles every dialog (they are `Screen`
  subclasses) and made them opaque; style the default screen by its id (`#_default`).
- Textual centres markdown headings and colours list bullets blue by default; both are reset in
  the app's CSS. Plain strings in a `Static` stay strings (only `Text` has `.plain`).
- Styled text reaches a real terminal in pieces, so a live test looks for one word, not a phrase.
- Still to try on a real terminal: whether Shift+Enter and Option+Enter reach the app
  (`\` + Enter and Ctrl+J always work), and how to copy text with the mouse.

## Streaming, as built (items 20b and 20b2)

- Providers stream through `complete(request, on_text)`; the agent asks for it only when the chat
  sets `stream_text`, so `agentos run` and the tests keep whole replies.
- A secret cut between pieces is never shown: the stream redactor keeps back the last `hold`
  characters (one less than the longest spelling of any secret). A short reply therefore shows
  all at once at the end; a long one trails by `hold` characters. If a call is cancelled or fails,
  the kept-back end is dropped, because it may be the start of a secret.
- The screen appends each escaped piece to a markdown stream; when the whole reply arrives it
  replaces the text with the final version, which shows each link's address.
- Still to check on the real providers (item 25): that the hand-written stream fixtures match what
  Together, Gemini and OpenAI really send, and that OpenAI-style providers report usage when
  streaming.


## Help, version and wrong arguments (items 170-171, PLAN 19)

- `agentos --help`, `-h` or `help`: the full command list on standard output, exit 0. `agentos COMMAND --help`: that command's usage, one line on what it does and an example, exit 0. Neither needs a config file, a key, the database or the network.
- `agentos --version` or `-V`: `agentos <version>` from the installed package.
- A typo in the command name names it and suggests the closest command with its usage; with nothing close, the full list.
- A known command typed wrong says what is wrong in one line, then shows only its own usage, exit 2.
- Everything is built from the one table in `cli/usage.py`; each row has its usage, its description and one example.

## `agentos uninstall` (PLAN 23)

Lists what it will remove (the AgentOS home, the connectors' state folder, the keychain entries it can name, a running server, the `uv tool` install) with sizes, then needs the typed word `uninstall` (`--yes` for scripts, still listing). It can keep a 0600 copy of the audit log first. Order: stop the server, data, keychain, program last; it stops at the first failure. It never follows a link out of the home, refuses `/`, the user's home or a folder not named like AgentOS's, never touches `.env` (one found inside the home is left and reported), the git clone or its `.venv`. The audit copy is a SQLite backup. No tool, chat, MCP or API path can run it.
