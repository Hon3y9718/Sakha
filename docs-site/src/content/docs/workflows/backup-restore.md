---
title: "Back up and restore"
description: "Which files hold your Sakha data, how to copy them safely while the server is stopped, and what a restore brings back."
---

Everything Sakha remembers is in one folder, plus your keys, which live elsewhere on purpose. A backup is a copy of that folder taken while the server is stopped. A restore puts it back. The folder holds two SQLite databases, so copy it only when nothing is writing to it.

## What to back up

<svg role="img" viewBox="0 0 420 218" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Backup and restore</title>
<defs><marker id="br" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Stop the server</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#br)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Copy the data folder and .agentos-connectors</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#br)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Restore: same or newer version, fix modes</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#br)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Add keys again, start, run doctor</text>
</svg>

| Item | Where | Why it matters |
|---|---|---|
| The data folder | `~/.agentos` on a Mac, or the folder named by `AGENTOS_HOME`. On the VPS runbook it is `/var/lib/agentos/.agentos`. | Holds the items below. |
| `agentos.db` | In the folder | Audit log, tasks, standing orders, logs and confirmed connector tool fingerprints. |
| `devices.db` | In the folder | Paired devices, as hashes. |
| `config.toml` | In the folder | Your settings and folder grants. |
| skills.lock and `skills/` | In the folder | Installed skills. |
| `.agentos-connectors/` | Next to the folder | State of outside tool servers. |
| Your keys | Keychain on a Mac, or the environment file on a server | Not in the folder. Keep a record of where you got each key so you can add it again. |

You do not need the server.pid and server.log files.

## Back up

1. Stop the server so no database is half written.

   ```
   agentos stop
   ```

   On the VPS use `sudo systemctl stop agentos` instead.
2. Copy the data folder and the `.agentos-connectors` folder next to it. For example, on a Mac:

   ```
   cp -Rp ~/.agentos ~/agentos-backup
   ```

   Keep the copy private, because it holds your audit history and settings. Do not put it in a shared or synced folder.
3. Start the server again with `agentos serve`, or `sudo systemctl start agentos`.

To copy only the audit log, `agentos uninstall --keep-audit PATH` makes a private copy using SQLite's own backup, but it also deletes everything else, so use it only when you are leaving.

## Restore

1. Install the same or a newer version of Sakha. An older version refuses a settings file written by a newer one.
2. Stop the server.
3. Put the folder back where it was, with access only for you:

   ```
   chmod 700 ~/.agentos
   chmod 600 ~/.agentos/agentos.db ~/.agentos/devices.db ~/.agentos/config.toml
   ```

   Sakha warns at start if other users can read the folder or these files.
4. Add your keys again if this is a new machine: `agentos keys`.
5. Start the server, then run `agentos doctor` and `agentos tasks` to check that your history is there.

## Things to know

- Restoring an old `devices.db` brings back devices you had revoked since. Revoke them again with `agentos devices revoke NAME`.
- Paired computers keep their token in their own keychain, so they work again at once if the server's `devices.db` was restored.
- The audit log is append-only inside Sakha, but a file copy is just a file. Keep backups where you would keep any private record.

See [Data and storage](/architecture/data-and-storage/) for what each table holds.

## Next

Continue with [Add a Google account](/workflows/add-google-account/).
