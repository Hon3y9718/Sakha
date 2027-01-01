---
title: "The data folder"
description: "Every file Sakha keeps on disk, where it lives, and what you lose if you delete it."
---

Sakha keeps everything it owns in one folder, called the data folder. It holds your settings, the audit log, the list of paired devices, your skills and a few small helper files. By default it is `~/.agentos`. The folder is private to you (mode 700), and Sakha warns you at start if another user on the machine could read the folder, the settings file or the database.

## Where it is

- By default: `~/.agentos`.
- To use another place, set the `AGENTOS_HOME` environment variable before you start. The code that picks the folder is `resolve_home` in `src/agentos/cli/home.py`.
- File tools and the shell can never reach this folder. It is on the list of places that may not be granted, so an agent cannot read your settings or keys through them.

## What is inside

```text
~/.agentos/
  config.toml        your settings, commented, plain text
  agentos.db         audit log, tasks, standing orders, logs, connector fingerprints
  devices.db         paired devices and one-time pairing codes
  keys.env           API keys, only where there is no keychain
  server.pid         process id of the background server, while it runs
  server.log         what the background server printed
  history/           the messages you typed, one file per working folder
  skills/            installed skills, one folder each
  skill-drafts/      skills the agent proposed, waiting for your review
  skills.lock        where each installed skill came from, and its hash
```

| Name | What it holds | If you delete it |
|---|---|---|
| `config.toml` | Every setting. Written at first use with all defaults and a comment for each. | Sakha writes a fresh default file at next start. Your changes are gone. |
| `agentos.db` | The audit log (every action: who, what, when, result), task records, standing orders, and the structured logs. | You lose the history. Sakha creates an empty one. |
| `devices.db` | The devices you paired, and a hash of each token (never the token). | Every phone, client and remote computer must pair again. |
| `keys.env` | Provider API keys as `NAME=value` lines, written through a temporary file and then swapped in. | You must add your keys again with `agentos keys`. |
| `history/` | Up and Down recall. Secrets are redacted before saving. At most 1000 messages per working folder. | You lose recall of old messages. |
| `skills/` | The skills you installed. | Those skills are gone and must be installed again. |
| `skill-drafts/` | Drafts the agent proposed, at most 20. Nothing here is active. | The drafts are gone. |

The two files named server.pid and server.log are only there while you use the background server. `agentos stop` and `agentos status` read the process id; `agentos serve --logs` shows the log.

## Keys: keychain first

On a Mac, API keys live in the system keychain, not in a file. `keys.env` is the fallback on a machine with no keychain, such as a server. Keys are never written to `config.toml`: that file holds only the names of the environment variables that carry them.

## Two things that live elsewhere

- Connector state: each outside tool server (see [Connectors and MCP](/architecture/connectors-and-mcp/)) gets its own folder next to the data folder, named `.agentos-connectors/<name>`, not inside it. Uninstall removes it too.
- Debug exports are written to the folder you ran the command in, not to the data folder. See [Debug and doctor](/usage/debug-and-doctor/).

## Backing up and removing

- To back up, stop the server, then copy the whole folder. See [Backup and restore](/workflows/backup-restore/).
- `agentos uninstall` lists what it will remove and deletes it only after you type the confirmation word. `--keep-audit PATH` saves a copy of the audit log first. See [Uninstall](/usage/uninstall/).
- To see what is stored and what leaves your machine, read [Privacy and data](/safety/privacy-and-data/). For how the storage is built, read [Data and storage](/architecture/data-and-storage/).

## Next

Continue with [Allowed folders](/files/allowed-folders/).
