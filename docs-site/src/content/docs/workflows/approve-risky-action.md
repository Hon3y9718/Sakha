---
title: "Approve a risky action"
description: "What happens when an agent wants to send, delete, overwrite or run a command, and how you answer on each device."
---

Sakha asks before it does anything risky: overwriting or deleting a file, running a shell command that changes things, using an untrusted tool, or reading a folder it has not been given. You see the exact action and answer yes or no. This page walks through one approval and then shows where the question appears on each device.

## The flow

<svg role="img" viewBox="0 0 420 276" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Approval flow</title>
<defs><marker id="ap" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Agent wants a risky action</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#ap)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Gate says: ask the user</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#ap)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">You see the exact action on your device</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#ap)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Yes: it runs once.  No or silence: denied</text>
<line x1="210.0" y1="214" x2="210.0" y2="234" stroke="currentColor" stroke-width="1.5" marker-end="url(#ap)"/>
<rect x="4" y="236" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Both answers go to the audit log</text>
</svg>

## Try it in the terminal chat

1. Start the chat with `agentos`.
2. Ask for something that changes a file, for example "create a file called notes.txt in my allowed folder with a shopping list".
3. A dialog appears at the bottom showing exactly what will happen, for example `overwrite notes.txt` or the full shell command. The pointer starts on No, and Enter takes Yes only after you move the pointer there yourself.
4. Press `y` or `1` to approve. Press `n` or `2` to refuse, and you may type a reason that goes back to the model. Escape also refuses. Ctrl+C cancels the whole task.
5. If several requests wait, the dialog says how many more are queued behind it.
6. The task goes on. An approved action runs once. A refused one returns "denied by the user" to the model, which usually tries another way or stops.

To check what was recorded, run `agentos tasks`, then `agentos audit TASK_ID` with the id it shows. You will see `approval_requested` and `approval_answered` with the answer and the channel.

## On other devices

| Where | How you answer |
|---|---|
| Terminal chat | The dialog above. |
| Another computer paired to a server | Run `agentos remote approvals`. It lists waiting requests and asks you the same question. |
| Browser | Open the approvals page of the server. Step one shows the exact action with Refuse focused and a "Review to approve" button. Step two shows it again, and Approve needs a deliberate click. |
| Phone | Planned. The app is not built yet. |

The first device to answer decides, and later answers are told it was already decided.

```
agentos remote approvals
```

## When nobody answers

- `agentos run "..."` has no one to ask, so any risky step is denied with "no approver is available". Use the chat or a server with a paired device for tasks that need approval.
- On a server, a request waits up to `server.approval_timeout_secs` (900 seconds by default). After that it is denied. Silence never approves.
- A standing order waits `orders.approval_wait_minutes` (60 by default), then the step is denied.

## What cannot approve

A program paired as a `client`, an MCP caller and a coding sub-agent cannot approve anything, not even the task they started. Only your own `device` tokens and the terminal can. If a tool from an outside server asks, it asks every time until you add the server to `policy.trusted_external`.

## Next

Continue with [Nightly standing order](/workflows/nightly-standing-order/).
