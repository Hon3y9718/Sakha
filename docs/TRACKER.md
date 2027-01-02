# Tracker: where everything stands

A plain-language snapshot for the owner. The coordinator updates it; the PMs keep the detailed
state in `docs/STATE.md` and `docs/TODO.md`, which are the lists of record. If they disagree with
this page, they are right and this page is stale.

**Last updated:** 2026-12-31 (evening). Wave 1: `setup-ux` (#214) and `mcp-server` (#194, #203, #216) are in `main`; `access-defaults` and `connectors-b` are still running. Delegation is paused and moved to v2 (owner, 2026-12-31): its work is saved on the branches `delegation`, `delegation-50-workspace-b` (PR #218) and `delegation-71-claude-b` (committed locally, not pushed). Step 2 starts when the `access-defaults` PR into `main` opens: first the settings and pairing step (items 177-179, 184, 185), then the rename to `sakha` once every open PR is merged (PLAN 28), then the evals re-record and the install channels (PLAN 27), and the family of agents (PLAN 26, items 199-219) is part of step 2 too (owner, 2026-12-31; it starts on the owner's go).

## In `main` today (what you can test now)

- Core, agent loop, permission gate, audit log, chat in the terminal, file and shell tools.
- Evals with recorded replies (10 cases).
- Web interface with the chat-first home and eight themes.
- Setup wizards, folder trust, config commands, debug export.
- Standing orders (scheduler).
- Remote use of a server (`sakha remote`), CI and releases, Linux sandbox tests.
- MCP client: add outside tool servers (`sakha connectors`), live-checked against a real server.
- `--help`, `--version`, specific wrong-argument errors, typo suggestions.
- Docs: hosting runbooks, `docs/setup/` (Google OAuth steps), `docs/future-additions/`.

## Being built now (step branches, one pull request into `main` each at the end)

| Step branch | What it adds | Done | Left | Then you |
|---|---|---|---|---|
| `setup-ux` | Background `serve`, server starts with chat, token budget, `sakha uninstall`, `config diff`/`reset`, first-run fixes, assistant runs Sakha's own jobs from chat, `-v` and any casing | Background server, `serve` commands, auto-start, token budget, uninstall, config diff and reset, `-v` and casing | PR #174 and PR #180 (each needs one mutation run), item 189 (own web address, `server_status`), whole suite, then the PR into `main`; web Settings pages and pairing from chat go to a second PR | Merge the step PR; say yes or no to shortening `setup` to two questions |
| `mcp-server` | Sakha as an MCP server for Claude Code and others, phone approvals, client tasks wait for your yes, debug download, `sakha pair` with QR | Phone approvals, client tasks waiting, debug download, `sakha pair` (#182) | Item 117 (`sakha mcp` bridge: code written, needs one mutation run and a PR), whole suite, PR into `main` | Merge the step PR, then approve live check 120 |
| `connectors-b` | Google (Gmail, Drive, Calendar) through Google's MCP servers | Tool table, drafts-only, 30-day data expiry, 42 safety tests | Google sign-in (144a, written, not pushed), connect and disconnect commands, keep-this-host offer, whole suite, PR into `main` | Merge the step PR, create the OAuth client, approve live check 147 |

## Planned, waiting for you (docs only, nothing built)

| Plan | What | Pull request |
|---|---|---|
| Folder access | Own workspace `~/Sakha`, default read places, a confirm dialog for other folders, headless default scope | #188 |
| Family of agents | Helpers and always-on members, cost limits built in code, per-agent prompts, memory (no graphs) | #191 |
| Interactive onboarding | Two questions with arrow keys and mouse (inside `setup-ux`) | in `setup-ux` |

## Not started

| Step | What | Waits on |
|---|---|---|
| `delegation` | Coding agents (Claude Code and Codex) through the sandbox, approval every time | Spike (#166), core request types | Project copy safety fix (50), Claude Code adapter (71), Codex adapter, the tool, chat view | v2 (owner, 2026-12-31); live check 96 goes with it |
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

- The Mac has 8 GB of memory, so PMs run one worker at a time. Mutation runs on GitHub, at most 3 at once, never on the Mac.
- A usage limit can pause every agent for hours; their work is saved and they resume.

## Rough timing

- First four step pull requests ready to test: about 1 to 3 days.
- Live checks: a few hours each once approved.
- Everything in the plan done and live-checked: about 3 to 5 weeks (mobile, voice and hands are the longest).
- These are estimates and move with usage limits, memory and review speed.
