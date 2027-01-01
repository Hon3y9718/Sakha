---
title: "Roadmap"
description: "What is built, what comes before v0.0.1, the later steps, and what is pushed to version 2, taken from the tracker and the build order."
---

This page says where Sakha stands and what comes next. It is a snapshot from `docs/TRACKER.md` and the build order in CLAUDE.md, written on 2026-12-31. If those files disagree with this page, they are right. The work is organised in numbered steps. Each step lives on its own branch and reaches `main` through one pull request that the owner merges.

## Built and on `main`

- The core: agent loop, permission gate, audit log, chat in the terminal, file and shell tools (step 1, with the coding tools of step 1b).
- Evals with recorded replies (15 cases).
- The browser interface, with a chat-first home and eight themes.
- Setup wizards, folder trust, config commands and the debug export.
- Standing orders (the scheduler).
- Remote use of a server (`agentos remote`), CI and releases, Linux sandbox tests.
- The MCP client: add outside tool servers with `agentos connectors`.
- Clear help, `--version`, specific errors for wrong arguments and typo suggestions.
- Sakha as an MCP server for other agents (Claude Code and others), phone-style approvals, and pairing with a QR code.

## Before v0.0.1

The first release needs these to land. Their state is in `docs/STATE.md`.

| Work | State |
|---|---|
| Google (Gmail, Drive, Calendar) through Google's own MCP servers | The connect and disconnect commands are on `main`; waits for the owner's OAuth client and a live check |
| Folder access: own workspace, default read places, confirm dialog | On its own branch, not yet on `main` |
| Settings and pairing step (settings over the server and web, pairing from chat) | Next |
| The rename from `agentos` to `sakha` | Waits until every open pull request is merged |
| Evals re-recorded after the rename | After the rename |
| Install channels: script, uv, pipx, Homebrew, npm | Written on its own branch; the first tag waits for the rename |
| Docker install and a public address for the server | Planned, waiting for the owner's approval |
| The family of agents (helpers and always-on members, budgets enforced in code) | Planned as part of step 2, starts on the owner's go |
| This documentation site | Being written |

`v0.0.1` is not tagged yet. See [Release](/maintainers/release/).

## The later steps

| Step | What | Waits on |
|---|---|---|
| 3 | Standing orders (built for the terminal chat) | Running them on a server, see [Known issues](/maintainers/known-issues/) |
| 4 | Headless server on a VPS: service file, keys, live check | The owner chooses and creates the host |
| 8 | Hands: OS control on the Mac through the hands contract and `cua-driver` | The owner installs the pinned driver |
| 9 | Voice: push-to-talk, then a wake word, on the device | Engine downloads (new hosts to approve), a microphone check |
| 10 | Mobile app in Flutter: pairing, tasks, approvals | Flutter and its packages (approval), a real phone |
| Final | One mutation sweep over everything, module by module | Everything else done |

There is no phone app yet. The phone pages in these docs describe what is planned, except pairing and approvals from a browser, which work.

## Moved to version 2

- **Coding-agent delegation** (Claude Code and Codex) was step 7. On 2026-12-31 the owner moved it to v2. Its work is saved on the branches `delegation`, `delegation-50-workspace-b` and `delegation-71-claude-b`. CLAUDE.md's build order still lists it as step 7, because only the owner changes that file.
- **Windows and Linux desktop control**, and **more than one user**. v1 is macOS for OS control and single user.
- **Hosted accounts**, written up in `docs/future-additions/`, only after every step above.

## Rough timing

The tracker estimates a few days for the first step pull requests, a few hours per live check once approved, and about three to five weeks for everything in the plan with live checks, with mobile, voice and hands the longest. These move with usage limits, memory on the build machine and review speed.

## Next

Continue with [Commands](/reference/commands/).
