# Tracker: where everything stands

A plain-language snapshot for the owner. The coordinator updates it; the PMs keep the detailed
state in `docs/STATE.md` and `docs/TODO.md`, which are the lists of record. If they disagree with
this page, they are right and this page is stale.

**Last updated:** 2026-12-26.

## In `main` today (what you can test now)

- Core, agent loop, permission gate, audit log, chat in the terminal, file and shell tools.
- Evals with recorded replies (10 cases).
- Web interface with the chat-first home and eight themes.
- Setup wizards, folder trust, config commands, debug export.
- Standing orders (scheduler).
- Remote use of a server (`agentos remote`), CI and releases, Linux sandbox tests.
- MCP client: add outside tool servers (`agentos connectors`), live-checked against a real server.
- `--help`, `--version`, specific wrong-argument errors, typo suggestions.
- Docs: hosting runbooks, `docs/setup/` (Google OAuth steps), `docs/future-additions/`.

## Being built now (step branches, one pull request into `main` each at the end)

| Step branch | What it adds | Done | Left | Then you |
|---|---|---|---|---|
| `setup-ux` | Background `serve` and `stop`/`status`, server starts when chat opens, token budget instead of the $1 limit, `agentos uninstall`, `config diff` and `reset`, first-run key prompt that names the provider, assistant runs AgentOS's own jobs from chat, `-v` and any-casing | Background server, `serve` commands, auto-start, token budget, uninstall, config diff and reset | Chat tools (PR open), config file bug fix, onboarding look, doctor fix, `-v` and casing, server-status tool, pairing and settings from chat, web settings | Merge the step PR |
| `mcp-server` | AgentOS as an MCP server for Claude Code and others, phone approvals, client tasks wait for your yes, debug download, `agentos pair` with QR | Phone approvals, client tasks waiting, debug download | `agentos mcp` bridge, `agentos pair` | Merge the step PR, then approve live check 120 |
| `delegation` | Coding agents (Claude Code and Codex) through the sandbox, approval every time | Spike, core request types | Project copy safety fix, Claude Code adapter, Codex adapter, the tool, chat view | Merge the step PR, then approve live check 96 |
| `connectors-b` | Google (Gmail, Drive, Calendar) through Google's MCP servers | Tool table, drafts-only, 30-day data expiry, safety tests | Google sign-in, connect and disconnect commands, keep-this-host offer | Merge the step PR, create the OAuth client, approve live check 147 |

## Not started

| Step | What | Waits on |
|---|---|---|
| Hands (step 8) | OS control on the Mac through the hands contract | You install the pinned driver |
| Voice (step 9) | Push-to-talk, then wake word, on device | Engine downloads (new hosts to approve), a microphone check by you |
| Mobile (step 10) | Flutter app: pairing, tasks, approvals | Flutter and its packages (approval), a real phone |
| Hosting items (58, 76, 94, 162) | The server on a VPS, updater, live check there | You choosing and creating the host |
| Final mutation sweep (item 24) | Mutation tests over everything, one module at a time | Everything else done |
| Hosted accounts spike | `docs/future-additions/` | Only after every step above is finished |

## Needs you

1. Merge the step pull requests as they arrive.
2. Google: create the OAuth client (`docs/setup/google-oauth.md`), then approve live check 147.
3. Approve live check 120 (MCP server) with a named model and budget (proposed `gpt-4.1-mini`, $0.50).
4. Choose the hosting provider.
5. Decide on Flutter and the voice engines (new packages and hosts).
6. Turn on "Require branches to be up to date before merging" in GitHub, so two pull requests cannot break `main` together again.

## Known limits right now

- The Mac has 8 GB of memory, so PMs run one worker at a time and one mutation run at a time.
- A usage limit can pause every agent for hours; their work is saved and they resume.

## Rough timing

- First four step pull requests ready to test: about 1 to 3 days.
- Live checks: a few hours each once approved.
- Everything in the plan done and live-checked: about 3 to 5 weeks (mobile, voice and hands are the longest).
- These are estimates and move with usage limits, memory and review speed.
