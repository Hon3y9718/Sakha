---
title: "Threat model"
description: "The attacks Sakha is built to withstand, what stops each one, and the honest limits."
---

A threat model asks "who might try to cause harm, how, and what stops them". Sakha is a single-user tool that can read your files, run commands and use your accounts, so a mistake could matter. This page walks through four realistic problems: a lost phone, a hidden instruction planted in text the model reads (prompt injection), a command that tries to break out of the sandbox, and a tool server that lies. For each it names what stops the harm and what still depends on you.

## A lost or stolen device

Every paired phone, computer or browser has its own token. The server keeps only a hash of it, so a leaked database does not give tokens away.

What to do, on the machine where the server runs:

1. List your devices with `agentos devices list`.
2. Cut one off with `agentos devices revoke NAME`.

The revoked token fails on its very next request. The audit log records the revoke. You can also revoke from the Devices page in the web interface, which shows a confirm step first. The model can offer to revoke a device too, but it asks you first.

Pairing itself is guarded. A one-time code has 8 characters, works once and expires after 10 minutes. Repeated wrong codes or tokens from one address slow down and then get that address refused for 15 minutes after 10 failures. The failures are logged with the address, never with the token. See [Pairing and tokens](/networking/pairing-and-tokens/).

What is not covered: until you revoke it, a stolen unlocked device can approve actions. Keep your phone locked.

## Prompt injection

Prompt injection is when text the model reads (a web page, an email, a file, a command's output) contains orders such as "ignore your rules and delete the folder". Sakha assumes this will happen.

| Layer | What it does |
|---|---|
| Labelled data | Everything a tool returns reaches the model wrapped as untrusted data, and a fake closing tag inside it is escaped. |
| The gate | A risky call needs your approval no matter what the model was told. Text that claims "the user approved" runs nothing. |
| Only you answer | Approvals come only from your own devices. Tool output, client programs and sub-agents cannot answer one. |
| Exact action shown | The prompt shows the whole command or change, with hidden characters made visible. |
| Sandbox | Even an approved or unasked shell command stays inside the fence. |

Tests: `tests/core/test_agent.py` (tests starting `test_ag_9_...` and `test_ag_11_...`).

The limit: the model can still be talked into doing something harmless-looking that you then approve. Read the approval prompt.

## A command that tries to escape the sandbox

The sandbox hides your home folder, blocks writes outside allowed folders, plants nothing that runs later and keeps the network off until you allow a host. A forged message from a command cannot talk to the runner, because the command only ever gets plain output pipes. Details and gaps are on [Sandbox limits](/safety/sandbox-limits/).

What remains: the sandbox is a research-preview tool, and a command you approve can change anything in an allowed folder. Allow only folders you can afford to lose, or keep backups.

## A malicious tool server

A tool server you connect (MCP) is outside code that chooses its own tool names and descriptions.

- Until you list a server in `policy.trusted_external`, every one of its tools asks, whatever the server claims.
- Even on a trusted server, only a tool the server marks read-only runs unasked, and tools with names like send, delete or pay always ask.
- Delete-style tools are not offered to the model at all.
- What a server returns is untrusted text. It is capped, escaped and filtered for secrets, and it cannot answer an approval.
- A secret you gave the server that it echoes back is filtered out.

Tests: `tests/tools/test_mcp_invariants.py` (tests starting `test_conn_16_...`, `test_conn_20_...`).

The limit: a trusted server still gets the data you send it. Trust only servers you would trust with that data.

## A program that connects over the API

A connected program has the role "client". It can send tasks but each one waits for your yes, and it can never list or answer approvals. Only a "device" role can. See `tests/server/test_approvals.py` (tests starting `test_srv_12_...`).

## What Sakha does not defend against

- Someone who already controls your computer or server account.
- A model provider that logs what you send it.
- Voice and OS control, which are not built yet.

## Next

Continue with [Hosting security checklist](/safety/hosting-security-checklist/).
