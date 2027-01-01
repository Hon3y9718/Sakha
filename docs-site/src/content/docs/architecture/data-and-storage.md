---
title: "Data and storage"
description: "Where Sakha keeps its files, which SQLite tables live in them, and which things are deliberately kept elsewhere."
---

Sakha keeps everything on the machine it runs on, in one private folder called the data folder. Most of it is two SQLite database files and one settings file. This page lists what is in there and why it is split this way. Keys are not in it, on purpose.

## The folder

<svg role="img" viewBox="0 0 420 276" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Data folder contents</title>
<defs><marker id="ds" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">config.toml: settings and grants</text>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos.db: audit, tasks, orders, logs</text>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">devices.db: device hashes, pairing codes</text>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">skills.lock and skills/</text>
<rect x="4" y="236" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">keys: keychain, not in the folder</text>
</svg>

The folder is `~/.agentos` by default, or the path in the `AGENTOS_HOME` environment variable. `resolve_home` and `prepare_home` in `src/agentos/cli/home.py` pick and create it. It is made private to you (mode 700), and Sakha warns if the folder, `config.toml` or `agentos.db` can be read by other users.

| Path | What it holds | Written by |
|---|---|---|
| `config.toml` | Your settings and folder grants. Never a key. | `src/agentos/store/configfile.py` |
| `agentos.db` | Audit log, task records, standing orders and their runs, log records, confirmed connector tool fingerprints. | `src/agentos/store/*.py` |
| `devices.db` | Paired devices (token hashes only) and pending pairing codes. | `src/agentos/store/devices.py` |
| server.pid, server.log | The running server's lock and its output. | `src/agentos/cli/daemon.py` |
| skills.lock, `skills/` | Skills you installed, where from, and their hashes. | `src/agentos/skills/` |

Next to the folder, not inside it, is `.agentos-connectors/`. Each outside tool server that runs under the sandbox gets its own state folder there, so the data folder itself can stay unreadable to the sandbox. See [Connectors and MCP](/architecture/connectors-and-mcp/).

## Tables in `agentos.db`

| Table | Module | Purpose |
|---|---|---|
| `audit_events` | `store/audit.py` | The append-only record. See [The audit log](/architecture/audit-log/). |
| `tasks` | `store/tasks.py` | One row per task: who started it, its text and how it ended. |
| `orders`, `order_runs` | `store/orders.py` | Standing orders and the state of their runs. |
| `logs` | `store/logs.py` | Diagnostic log rows that carry the task they belong to. |
| `fingerprints` | `store/connectors.py` | The tool fingerprints you confirmed for each connector. |

`devices.db` has `devices` and `pairing_codes` (`store/devices.py`).

## Why it is built this way

- **SQLite in plain files.** One user, one machine: no database server to run, secure or back up separately. `open_private_database` creates each file with mode 600 and applies its schema.
- **Each store wraps its own errors.** A store turns `OSError` and `sqlite3.Error` into its own error class, so callers never see a database detail, and the messages never carry a token or a code.
- **Secrets stay out.** API keys live in the operating system keychain, or in the environment on a server. The Google client secret and tokens also go to the keychain. Sakha's audit log and logs pass through the redactor. The settings file is checked on read, and one that holds something shaped like a key is rejected.
- **Only hashes of device tokens.** A copy of `devices.db` cannot be used to log in.
- **The store depends on core, never the reverse.** Core defines protocols such as `AuditLog` and `OrderStore`. The `store` package implements them.

## What is not in the folder

The repository checkout, its `.venv` and any `.env` file are yours, not Sakha's, and `agentos uninstall` leaves them alone. Model keys are not stored here. See [Back up and restore](/workflows/backup-restore/) for how to copy this folder safely, and [The data folder](/files/data-folder/) for the user-facing tour.

## Next

Continue with [Model adapters](/architecture/model-adapters/).
