# Tracker: where everything stands

A plain-language snapshot for the owner. The coordinator updates it; the PMs keep the detailed
state in `docs/STATE.md` and `docs/TODO.md`, which are the lists of record. If they disagree with
this page, they are right and this page is stale.

**Last updated:** 2027-01-03. Every step branch of wave 1 is in `main`, v0.0.1 is released (GitHub, PyPI and npm), and the last pull request (#289) added the complete wipe and the test tools. No PM or worker is running. Delegation is paused and moved to v2 (owner, 2026-12-31): its work is saved on the branches `delegation`, `delegation-50-workspace-b` (PR #218, still open) and `delegation-71-claude-b`. The family of agents is planned (PR #191 is merged) and starts only on the owner's go.

## In `main` today (what you can test now)

- Core, agent loop, permission gate, audit log, chat in the terminal, file and shell tools.
- First run and `sakha setup`: two questions, provider and a hidden key.
- Folder access: your own workspace `~/Sakha`, default read folders, a confirm dialog for other folders (`sakha folders`).
- Background server (`sakha serve`, `stop`, `status`), web interface with eight themes, pairing devices (`sakha devices`, `sakha pair`), settings and keys over the server, web and `sakha remote`, pairing from chat.
- MCP: Sakha as an MCP server for other agents (`sakha mcp`, phone approvals, client tasks wait for your yes) and as a client (`sakha connectors`).
- Google (Gmail, Drive, Calendar) through Google's MCP servers: `sakha connect google`, `disconnect google`, `connect drive-folder`, `connect calendar-ical`.
- Standing orders (`sakha orders`), now also run inside the server.
- Evals with recorded replies, debug export, `config diff` and `reset`, `--help`, typo suggestions.
- Install channels: release script, PyPI, Homebrew tap, npm. Docker for the headless server. nginx site files for `access.sakha.dev`.
- The product is named Sakha everywhere (the old name only in `docs/upgrading.md` and the old-name mover).
- **New, #289:** `sakha uninstall --complete-removal` wipes everything (workspace, old-name folders, keychain names, every installed copy) and says `clean` when nothing is left; `scripts/reset_sakha.py` reinstalls from a channel; `scripts/container_test.sh` makes a clean test container; `docs/testing-by-hand.md` says what to try in each part.
- Mutation testing now runs on GitHub only, at most 3 runs at once (CLAUDE.md, the agent briefs and `docs/design/ci.md` say so).

## Being built now

Nothing. No agent is running. Open pull request: #218 (delegation copy-safety fix, v2, paused).

## Next, in the order I recommend

| What | Why first | Where |
|---|---|---|
| Your hand test of the parts above | Finds what the tests cannot; use `docs/testing-by-hand.md` | you |
| After-the-release list (TODO 243 to 254) | Homebrew formula fix, evals replay in CI, `sakha trace`, wrong docs, PyPI attestation, docs site, known problems | PM, one step branch |
| Pairing-counter fix behind the proxy (TODO 242) | Waited only for the v0.0.1 tag, which now exists | PM |
| Family of agents (PLAN 26, items 199 to 219) | Planned and merged, ~21 items; needs a first wave that frees the machine | starts on your go |

## Not started

| Step | What | Waits on |
|---|---|---|
| `delegation` (v2) | Coding agents (Claude Code and Codex) through the sandbox, approval every time | Moved to v2 (owner, 2026-12-31); live check 96 goes with it |
| Hands (step 8) | OS control on the Mac through the hands contract | You install the pinned driver |
| Voice (step 9) | Push-to-talk, then wake word, on device | Engine downloads (new hosts to approve), a microphone check by you |
| Mobile (step 10) | Flutter app: pairing, tasks, approvals | Flutter and its packages (approval), a real phone |
| Final mutation sweep (item 24) | Mutation tests over everything, one module at a time, on GitHub | Everything else done |
| Hosted accounts spike | `docs/future-additions/` | Only after every step above is finished |

## Needs you

1. Merge pull requests as they arrive (only you merge into `main`).
2. Test by hand with `docs/testing-by-hand.md`; tell me what breaks.
3. Google: create the OAuth client (`docs/setup/google-oauth.md`), then approve live check 147.
4. Approve live check 120 (MCP server) with a named model and budget (proposed `gpt-4.1-mini`, $0.50).
5. Live check at `https://access.sakha.dev` (TODO 240) and the fresh-machine and upgrade checks (TODO 225, 231).
6. Push the fixed Homebrew formula to the tap (TODO 243; the tap still has the broken 0.0.1 one).
7. Decide on Flutter and the voice engines (new packages and hosts).
8. Turn on "Require branches to be up to date before merging" in GitHub, so two pull requests cannot break `main` together.

## Known limits right now

- The Mac has 8 GB of memory, so PMs run one worker at a time. Mutation runs on GitHub, at most 3 at once, never on the Mac.
- A usage limit can pause every agent for hours; their work is saved and they resume.
- Several `docs/TODO.md` boxes for work that is merged (for example 177 to 179, 183 to 185, 232 to 236, 241) are still unticked; the merged pull requests are the truth. A tidy-up is on the after-the-release list.
- `main` checkout on your Mac: run `git pull --ff-only origin main` and `uv sync` yourself (the guard stops agents from pulling `main`).

## Rough timing

- After-the-release list: about 2 to 4 days of agent work.
- Family of agents: about 1 to 2 weeks.
- Everything in the plan done and live-checked (mobile, voice, hands are the longest): about 3 to 5 weeks.
- These are estimates and move with usage limits, memory and review speed.
