# The plans at a glance

A short reading copy of the nine step plans, for the owner. The full plans (numbered, testable criteria) are in
the draft pull requests below, in `docs/PLAN.md` under each step's section. Nothing here is built yet.

| Step | Plan | Pull request | Items |
|---|---|---|---|
| 2 | Connectors (Gmail, Drive, Calendar) | #25 `plan-connectors` | 9 |
| 3 | Standing orders (scheduler) | #21 `plan-standing-orders` | 6 |
| 4 | Headless server, API, monitoring | #23 `plan-headless` | 11 |
| 5 | Eval harness | #20 `plan-evals` | 7 |
| 6 | MCP server | #19 `plan-mcp` | 9 |
| 7 | Coding-agent delegation | #24 `plan-delegation` | 8 |
| 8 | Hands (macOS control) | #17 `plan-hands` | 7 |
| 9 | Voice | #22 `plan-voice` | 8 |
| 10 | Mobile app | #18 `plan-mobile` | 9 |

Item numbers in the pull requests clashed (each planner started at 44). Steps 3, 4, 5, 7, 8, 9 and 10 are now
items 44-99 in one sequence (`docs/TODO.md`, with the build order); connectors and MCP are being replanned together. Every plan follows the same rules: agents act only on a user command or standing order,
risky actions always need the user's approval, every action is audited, secrets never reach logs or prompts, and
no caller or sub-agent can approve anything.

---

## Step 2: Connectors (Gmail, Drive, Calendar)
**What you get:** the agent can search and read mail, files and events, and act on them with your approval.
- **Sign-in:** browser sign-in with your own Google app. Refresh token in the keychain only, never printed, never in a URL, log, prompt or screen. Disconnect revokes at Google.
- **Gmail:** search and read are free, drafts don't ask. **Send and trash always ask** and show every To/Cc/Bcc, the subject and the full body; what is sent is exactly what you approved.
- **Calendar:** listing is free. Events with guests, and any change or delete, ask.
- **Drive:** search, read, new files are free. Overwrite, trash and share ask; "anyone with the link" is shown as PUBLIC.
- **Injection-proof:** text inside mail, files or events can never approve anything (tested through the real gate).

**Decide:** you create your own Google app (free, ~10 min, "In production"); permissions `gmail.modify` (never the permanent-delete one), `drive.readonly` + `drive.file`, `calendar.events`; keychain only; mail text goes to your model provider (stated at connect time); hosts: accounts.google.com, oauth2.googleapis.com, gmail.googleapis.com, www.googleapis.com; no new package. Live check uses your real account (a few cents).

## Step 3: Standing orders
**What you get:** tasks you create that run on a schedule, only while the chat is open.
- A small schedule language (`every weekday at 08:30`, `every 2 hours`, `once at ...`), time zones and daylight saving handled.
- Only you create, change or delete orders; the model has no tool for it. Every change is audited.
- A scheduled time never runs twice; a missed one runs at most once (if under 60 min late); runs never overlap; at most 2 at once; 500k tokens a day across all orders; pauses itself after 3 failures; one switch stops everything.
- Same gate and shell tiers as typed commands. A risky step nobody answers is denied after 60 minutes, never auto-approved.
- `agentos orders add` shows the schedule, zone and next 3 run times before you confirm.

**Decide:** chat-open only (always-on belongs to step 4); the 60-minute wait; the spending limits; shell rules same as chat; only you create orders; no new package.

## Step 4: Headless server (Linux VPS)
**What you get:** AgentOS running on a server, reachable from your desktop and phone.
- `agentos serve` takes tasks only from paired devices. One-time pairing code; the server keeps only a hash of each token; revoking is instant.
- Tasks API (send, list, read, cancel; a client sees only its own). Live event stream. Approvals go only to your own devices; first answer wins; unanswered requests are denied after 15 minutes.
- Monitoring: price table, cost per call, daily spend limit ($1 default), `/metrics`, `/health`, `agentos monitor`.
- Safe by default: listens on loopback or a private address only (Tailscale or SSH tunnel), refuses to run as root, shuts down cleanly, marks crashed tasks failed.
- Linux sandbox must start or the shell fails closed; checked live on the VPS. Systemd service, keys from systemd credentials.
- `agentos remote` lets your desktop pair, send tasks and approve.

**Decide:** sign-in model; no public port; only you approve; unattended rules; keys on the VPS (give it low-limit keys); no root for the agent; new packages Starlette and uvicorn (BSD-3); new hosts (Ubuntu mirror, Node, npm, Tailscale); VPS cost about $5-12/month, you create it; $1/day limit.

## Step 5: Eval harness
**What you get:** a way to measure the agent: task success, tool choice, safety and prompt-injection cases, cost, speed.
- One TOML file per case. Each runs in a throwaway home with the shell off; your files and keys are never touched.
- Offline replay from recorded replies (no network, same result every time). A recording that no longer matches is "stale", never a pass.
- A pass means every expectation holds, judged from the audit log, folder and reply.
- `agentos eval --live` for real runs (1-5 per case, token limit enforced). Reports pass rates by category and flags drops.

**Decide:** $5 budget for the step and a yes before each live run; models `gpt-4.1-mini` (optionally Gemini flash); recordings in the public repo with made-up data only; safety/injection cases must pass every live run; no new package.

## Step 6: MCP server
**What you get:** other agents can use AgentOS through MCP, safely.
- Four tools only for callers: `run_task`, `task_status`, `list_tasks`, `cancel_task`. Never direct shell or file access.
- Every caller task needs your yes before it starts; each caller sees and cancels only its own tasks; at most 2 running per caller; one revocable token per caller (stored as a hash).
- **A caller can never approve anything.** Risky steps wait in a pending-approvals table for your chat; a timeout counts as "no".
- AgentOS can also use outside MCP servers: sandboxed, off until you enable them, ask every time until you trust a server, results treated as untrusted, changed tools stay off until you look again.

**Decide:** four tools only; yes-before-start; the residual risk that a program under your own login could open the chat and approve (phone and notifications fix it later); outside servers need a Node runner change; no new package (not the official MCP package); no new hosts.

## Step 7: Coding-agent delegation (Claude Code, Codex)
**What you get:** the agent can hand heavy coding to Claude Code or Codex.
- Off until enabled. **Asks every time**, showing agent, folder, branch, hosts, limits and the full prompt; what is sent is exactly what you saw.
- Works in a separate private copy of a git repo inside your allowed folders; your checkout is never touched. Results come back as a branch `agentos/<task-id>`. AgentOS never merges, pushes or deletes.
- Always inside our sandbox, scrubbed environment, none of your AgentOS keys, never a bypass flag. It can never approve; its output is untrusted.
- Ctrl+C kills it within 2 seconds. Limits: 30 min and 50 turns default, $2 per run.

**Decide:** private copy (not a worktree); its own permission requests are refused automatically; a separate login folder you sign into once (Claude Code needs a subscription login, your API account has no credit); budget (2 live runs per agent, $1 each); hosts api.anthropic.com and api.openai.com only; no new packages (you install the programs).

## Step 8: Hands (macOS control)
**What you get:** the agent can use apps on your Mac, within strict limits.
- Seven tools only, all through the hands contract; a test proves only the adapter touches the driver.
- Off by default; local Mac chat only; never headless, API or MCP.
- Apps must be on your list; a built-in never-allowed list (terminals, password managers, Keychain Access, System Settings). Front app re-checked before every action.
- Reading and scrolling are free; **every click, typing, key press and app launch asks**, with full detail. Send/buy/pay/delete buttons are flagged. Any hands action from a standing order asks.
- Never types into password fields or types a known secret. Text-only to the model, no screenshots. Every action audited; 30 actions per task, 10 s per call.

**Decide:** cua-driver (MIT) from GitHub, pinned release and checksum, installed by you, never the AGPL part; Accessibility granted to the driver only; no browser in v1 (recommended); live checks under $1.

## Step 9: Voice
**What you get:** push-to-talk first, then a wake word.
- Off by default. Push-to-talk: press to start, press to stop, auto-stop on silence; the chat says "listening" in words and a sound; the microphone is never open while the indicator says otherwise.
- Speech-to-text runs on the Mac; only text leaves the voice package. Audio stays in memory and is dropped; logs hold no audio or transcript.
- A spoken command is a normal task (audit, redaction, gate). **Speech can never answer an approval dialog, not even "no".**
- Wake word: only while the chat is open, 2 s rolling window in memory, nothing before the wake word reaches the recogniser, 3 s countdown before sending that Esc cancels.
- Models download only through `agentos voice setup`, after a yes, pinned by hash.

**Decide:** local Whisper (whisper.cpp, MIT) and Vosk for the wake word (Apache-2.0); packages `sounddevice` and the engines; hosts huggingface.co and alphacephei.com; microphone permission goes to your terminal app; the push-to-talk key.

## Step 10: Mobile app (Flutter)
**What you get:** a phone app that sends tasks, follows them live and approves risky actions.
- Pairing with a one-time code that pins the server; token in the phone's Keychain or Keystore; list and revoke phones.
- Approvals show the exact action; default is never Approve; approving needs a second step plus the phone's unlock. First answer wins; only paired devices or the CLI can approve (never API, MCP or sub-agents).
- Notifications reveal nothing and have no Approve button. Push-to-talk turns speech to text on the phone only. Offline: the app says so, nothing is queued, approvals are never answered offline.
- Server text shown as plain escaped text; talks only to your paired server; no analytics.

**Decide:** your phone (Android first, side-loaded, free; Apple costs $99/year, Google Play $25 once) and the app id; Firebase push later (new package and hosts); four Dart packages (BSD-3); development download hosts (pub.dev and the platform tools).

---

## Build order once approved
1. **First, all at once:** the items that only add new files in every step (hands core, evals, voice engines, connectors sign-in and transport, MCP message reader, schedule language, mobile skeleton).
2. **Then one at a time:** items that share `core/config.py`, `core/task.py`, `cli/app.py` and `cli/commands.py`.
3. **Headless server before** the dependent items of mobile and MCP; they share its pending-approvals table.
4. **Live checks last** and only with your yes: they use real accounts and model credit (about $12 in total).

## What I need from you
- "Approve all as recommended", or say which to change.
- Your phone (Android or iPhone) and the app id; your Google app (you create it); the VPS provider (you create it); the push-to-talk key; the budgets above.
- A yes to a small batch of `CLAUDE.md` edits: the new design docs and folders, the new commands, and "up to 15 agents at once".
