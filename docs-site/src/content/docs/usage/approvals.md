---
title: "Approvals"
description: "What makes Sakha stop and ask, where you answer, and who can never answer for you."
---

An approval is Sakha stopping before a risky step and waiting for your yes or no. Sending, deleting, paying, using credentials and anything public always ask. This is a fixed rule, not a setting, and standing orders do not bypass it. Only you can answer: no model, tool, skill, connector or other program can approve, for itself or anyone else.

## What you see

A dialog shows the exact action, with hidden characters written out so nothing is disguised, and the reason it is asking. You answer with the keys it shows. Pressing Enter alone never approves. You can add a reason to a "no", and the agent sees it, so it can try another way.

Several requests queue up and open one at a time.

## What always asks

- Overwriting or editing a file, and deleting one.
- Shell commands that change things or use the network. Read-only commands may run without a question; see [Risk tiers](/safety/risk-tiers/).
- Tools from outside servers you have not marked as trusted. See [Connectors](/usage/connectors/).
- Every task a connected program starts through the [MCP server](/usage/mcp-server/): it waits for your yes before it begins.

## Where you can answer

| Where | How |
|---|---|
| The terminal chat | The dialog opens in the chat |
| The web page | Two steps: see the action, then "Review to approve" and a second confirmation; Refuse is focused first |
| Another terminal | `agentos remote approvals` lists the requests waiting on a paired server and lets you answer them |

The first answer from any place wins. Each answer is recorded with where it came from, and a late answer is told that the request has already been answered or has expired.

```
agentos remote approvals
```

`agentos remote add URL` pairs this computer with a server first; see [Remote CLI](/devices/remote-cli/).

## How long it waits

A request waits for `server.approval_timeout_secs` (900 seconds by default) on the server. A standing order waits `orders.approval_wait_minutes` (60 by default). If nobody answers in time, the step does not run. Waiting never counts as yes.

## Why two steps on the web

A web page could be tricked into a click you did not mean. So the page shows the action twice, and the approve button needs a confirmation issued for that one request and that one device. The page's script never sends anything. Read [Sessions and approvals](/networking/sessions-and-approvals/) for the mechanism.

## Check what was approved

Every question and every answer is in the audit log:

```
agentos tasks --limit 5
agentos audit TASK_ID
```

Use a real id from `agentos tasks`. See [Logs and the audit log](/operations/logs-and-audit-log/).

:::note[Arrives with v0.0.1]
The phone app is the planned place for approvals away from your desk. Today, use the web page over a private network.
:::

## Next

Continue with [Standing orders](/usage/standing-orders/).
