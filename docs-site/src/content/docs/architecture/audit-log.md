---
title: "The audit log"
description: "An append-only record of what every agent did, stored in SQLite with secrets removed before they are written."
---

The audit log is the permanent answer to "what did the agent do, and who let it". Every action writes an event with who did it, what it was, when, and how it ended. The log can only grow: the database itself refuses to change or delete an event.

## An event

<svg role="img" viewBox="0 0 558 52" width="100%" style="max-width:558px" xmlns="http://www.w3.org/2000/svg">
<title>Writing an audit event</title>
<defs><marker id="au" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="63.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Action</text>
<text x="63.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">about to run</text>
<line x1="122" y1="26.0" x2="146" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#au)"/>
<rect x="148" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="207.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Redactor</text>
<text x="207.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">removes secrets</text>
<line x1="266" y1="26.0" x2="290" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#au)"/>
<rect x="292" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="351.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">INSERT into</text>
<text x="351.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">audit_events</text>
<line x1="410" y1="26.0" x2="434" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#au)"/>
<rect x="436" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="495.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Triggers block</text>
<text x="495.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">change and delete</text>
</svg>

An `AuditEvent` (`src/agentos/core/audit.py`) holds:

| Field | Meaning |
|---|---|
| `id` | A unique id. |
| `at` | The time, in milliseconds. |
| `user` | The user. The model does not hard-code one user, so the field stays for later. |
| `task` | The task it belongs to, or none for things like a setting changed in the chat. |
| `actor` | Who did it: `user`, `agent`, `system`, `device` or `client`, plus a name. |
| `kind` | A short name such as `task_started`, `model_call`, `tool_called`, `tool_returned`, `tool_rejected`, `approval_requested`, `approval_answered`. |
| `outcome` | `ok`, `denied` or `error`. |
| `detail` | A JSON object with the details, for example the tool name, its arguments, the rule and the reason. |

## How it is stored

`SqliteAuditLog` in `src/agentos/store/audit.py` keeps events in one table, `audit_events`, inside `agentos.db` in the data folder. Two SQLite triggers abort any `UPDATE` or `DELETE` on that table with "audit events cannot be changed" or "cannot be deleted". The file is created readable only by its owner (mode 600) by `open_private_database`.

## Why it is built this way

- **No write, no action.** The loop records before it acts. If `append` raises `AuditError`, the task fails with "audit log unavailable" and the action does not run. An unrecorded action is treated as worse than a failed one (invariant 3).
- **Secrets are removed at the door.** `append` runs the actor name and the whole detail through the `Redactor` before writing. Even a tool that echoes a key into its output will have it masked in the log (invariant 4).
- **Append-only is enforced by the database.** A bug in Sakha cannot quietly rewrite history, because the triggers refuse it. The Python class has no update or delete method at all.
- **Small surface.** The `AuditLog` protocol has `append`, `for_task` and `without_task`. Other layers depend on that, not on SQLite.

## Reading it

- `agentos tasks` lists recent tasks, and `agentos audit TASK_ID` shows the events of one.
- `agentos logs` shows the separate diagnostic log, which lives in the same database file but is a different thing: logs are for debugging, the audit log is the record of actions.
- `agentos debug export` writes one zip that explains how and why each step happened. It is never uploaded.

## Limits worth knowing

The audit log is on the same disk as everything else, so a person with full access to the machine can delete the file. It protects against bugs and against agents, not against the machine's owner. Back it up like any other data. See [Back up and restore](/workflows/backup-restore/). `agentos uninstall --keep-audit PATH` copies it out before deleting the data folder.

## Next

Continue with [The shell sandbox](/architecture/shell-sandbox/).
