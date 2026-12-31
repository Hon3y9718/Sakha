---
title: "Concepts"
description: "The twelve words used across these docs, each defined once in plain language."
---

A handful of words come up everywhere in Sakha. Each is defined here once, with a pointer to the page that goes deeper. Skim the table, then return when a word is unfamiliar.

## The words

| Word | Plain meaning |
|---|---|
| Agent | A model plus a set of tools and instructions that works on a task. The chat talks to one main agent. |
| Task | One job you asked for, from your request to the final reply. Each task has an id and a record you can list with `agentos tasks`. |
| Tool | One thing an agent may do, such as read a file, edit a file, or run a shell command. Every tool call passes the permission gate. |
| Approval | Your yes or no on a risky action. It always comes from you, in the terminal, the web page or a paired device. See [Approvals](/usage/approvals/). |
| Risk tier | How dangerous a shell command is, from read-only up to destructive or forbidden. Higher tiers ask, and some are refused. See [Risk tiers](/safety/risk-tiers/). |
| Standing order | A task you set to repeat on a schedule, such as every morning. It still asks before anything risky. See [Standing orders](/usage/standing-orders/). |
| Connector | A source of outside tools, usually an MCP server, such as Gmail through Google's servers. See [Connectors](/usage/connectors/). |
| Skill | A folder with a `SKILL.md`: written instructions for a routine you repeat. It never widens permissions. See [Skills](/usage/skills/). |
| Device | A paired program you own, such as a browser or a Mac, that may answer approvals. Paired with a one-time code. |
| Client | A paired program that may run tasks but can never approve anything. Other agents calling Sakha are clients. |
| Grant | A record of a folder you allowed Sakha to use, saved when you say yes. |
| Headless | Running with no screen: the server mode, usually on a Linux VPS. |
| Local | Running on your own computer, in the chat, where Sakha could later use the machine itself. |

## How they fit

```text
you -> agent -> tool call -> permission gate -> (ask you if risky) -> tool runs -> audit log
```

An agent never runs a tool directly. The gate decides: allow, ask, or refuse. Whatever happens, one line goes to the audit log with who, what, when and the result.

## Device and client

Two kinds of paired program exist, and the difference is a safety rule. A device can answer approvals. A client cannot, even if its owner wants it to. This is why a coding agent or an MCP caller cannot approve its own requests. `agentos devices add NAME --kind device` makes the first kind; `--kind client` makes the second.

## Local and headless together

You can run both. A server on a VPS (headless) holds the agents and standing orders. Your Mac or browser connects to it as a device. See [Choose your setup](/start-here/choose-your-setup/).

## Next

Continue with [What is Sakha](/get-started/what-is-sakha/).
