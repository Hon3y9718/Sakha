---
title: "Design docs"
description: "An index of the design documents in docs/design, with what each covers and whether it is built."
---

The design docs are where a decision is explained before and after it is built. They sit in `docs/design/` in the repository. CLAUDE.md says: before you work on an area, read its doc, and keep it up to date when a decision changes it. This page is an index, so you can find the right one. Some describe things that are built. Others describe plans that are not built yet, and they say so at the top.

## How to use them

- Each file starts with a status line. Look for words such as "built", "proposal" or "not built" before you rely on it.
- The CLAUDE.md invariants and rules win over any design doc.
- The plan (`docs/PLAN.md`) holds the numbered acceptance criteria; the design docs hold the reasoning. The decisions that changed them are in [Decision log](/maintainers/decision-log/).

## The index

| File | What it covers | Status |
|---|---|---|
| `models.md` | Provider adapters, bring your own keys, no vendor libraries. | Built |
| `shell.md` | The shell tool, risk tiers, and the `srt` sandbox through `srt-runner/`. Never unsandboxed. | Built |
| `mcp.md` | The MCP client, connectors, Google through Google's own MCP servers, questions from servers. | Built |
| `integrations.md` | AgentOS as an MCP server and HTTP API for other agents, and coding-agent delegation. | Server built; delegation moved to v2 |
| `settings.md` | The config file defaults, and who may change which setting. | Built |
| `cli.md` | The terminal app: screens, slash commands, skills, input, approvals. | Built, long |
| `web.md` | The browser interface: cookie session, content security policy, two-step approvals. | Built |
| `web-design-brief.md` | A brief to hand to a designer: what each screen shows and the limits. | Reference |
| `character-brief.md` | An art brief for the assistant's illustrated character. | Reference, placeholder art in use |
| `deployment.md` | Headless server on a VPS: a non-root user, the sudo allowlist, credentials. | Code built; the live host is not |
| `observability.md` | Logging, metrics, the dashboard and the eval harness. | Mostly built |
| `ci.md` | The GitHub checks on every pull request, releases, and mutation testing on GitHub. | Built |
| `agents.md` | The family of agents: helpers and always-on members, with a budget the code enforces. | Proposed, not built |
| `os-control.md` | The hands contract and `cua-driver` in bounded mode, macOS first. | Not built |
| `voice.md` | Push-to-talk and wake word, on the device. | Proposed, not built |
| `mobile.md` | The Flutter phone app: pairing, tasks, approvals. | Proposed, not built |

## When to read which

- Changing what the agent may do without asking: `shell.md`, and the permission gate in [Permission gate](/architecture/permission-gate/).
- Adding a tool source: `mcp.md`, then [Add a connector](/maintainers/add-a-connector/).
- Changing a setting: `settings.md`, then [Add a setting](/maintainers/add-a-setting/).
- Changing the browser pages: `web.md`.
- Releases and CI: `ci.md`, then [Release](/maintainers/release/).
- Deploying on a server: `deployment.md`, and [Install on a VPS](/get-started/install-vps/).

## Keeping them true

When you change behaviour, change the doc in the same pull request. If a doc and the code disagree, the code is what runs, so find out which is wrong and fix the other. The docs you are reading now are checked against the code for every command, setting and file named on a page.

## Next

Continue with [Decision log](/maintainers/decision-log/).
