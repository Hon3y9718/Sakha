---
title: "Monitoring"
description: "Read the server's figures: tasks, errors, model calls and spend."
---

The server counts what it does and shows the counts. You can read them in the terminal, in the web page and from a program with a device token. The figures are numbers and short words, never the text of a task, a reply or a key. Nothing is sent anywhere.

## The quick look

```
agentos monitor
```

It prints lines like these, with your own numbers:

```text
uptime: 0d 2h 15m
shell sandbox: ok
running tasks: 0
pending approvals: 0
tasks in 24h: 5 succeeded, 0 failed, 1 cancelled
errors in 24h: 0
model calls in 24h: 12 (9800 tokens in, 1400 out, 850 ms on average)
spend: $0.04 today, $0.31 this month
```

| Line | Meaning |
|---|---|
| uptime | How long the server has run |
| shell sandbox | Whether the sandbox for shell commands works |
| running tasks, pending approvals | What is in progress and what waits for you |
| tasks in 24h | How tasks ended in the last day |
| errors in 24h | Error rows in the log over the last day |
| model calls in 24h | Calls, tokens in and out, average time |
| spend | Dollars today and this month (UTC day and month) |

## Spend needs prices

Sakha ships no price list and never fetches prices online. A model call has a cost only if you put that model's prices in your config file. A call with no price is shown as `cost unknown`, or `some calls unpriced` next to the partial total. It is never shown as $0. See [Cost control](/operations/cost-control/).

## For programs

The server has two read-only addresses:

| Address | Who may read it | Returns |
|---|---|---|
| `/metrics` | A paired device only (not a client) | The same figures as JSON |
| `/health` | Any paired token | `ready`, `database`, `sandbox` |

Both answer only for a valid token, so the server never shows figures to strangers. Export formats for other monitoring tools are planned and not built. See [Health and doctor](/operations/health-and-doctor/).

## Where else to look

- The web page shows a status screen and lets you browse past tasks and logs. See [The web page](/usage/web-page/).
- `agentos tasks`, `agentos logs` and `agentos audit TASK_ID` give detail for one task. See [Logs and the audit log](/operations/logs-and-audit-log/).
- On a server run as a service: `journalctl -u agentos -f` follows its log live.

## What to watch

- Errors in 24h above zero: read `agentos logs --level error`.
- Pending approvals that stay above zero: something waits for you.
- Spend or the token count climbing fast: check orders and clients. See [Cost control](/operations/cost-control/).

## Next

Continue with [Resources](/operations/resources/).
