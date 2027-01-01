---
title: "Update the server"
description: "What the repository supports for updating a running server today, how to roll back, and what is not automated."
---

Updating means running newer Sakha code against the same data folder. Today this is a manual job. There is no `agentos update` command, and the self-updating timer described in the design notes is not built. This page gives the safe order of steps for each install and says plainly what you must do yourself.

## The safe order

<svg role="img" viewBox="0 0 420 276" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Update order</title>
<defs><marker id="us" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Back up the data folder</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#us)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Stop the server</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#us)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Get the new code</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#us)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Start, then check version and doctor</text>
<line x1="210.0" y1="214" x2="210.0" y2="234" stroke="currentColor" stroke-width="1.5" marker-end="url(#us)"/>
<rect x="4" y="236" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">If wrong: roll back and restore config</text>
</svg>

## Before you start

1. Back up the data folder. See [Back up and restore](/workflows/backup-restore/).
2. Note the running version with `agentos --version`, and the commit if you installed from a checkout.
3. Choose a quiet moment. Restarting stops running tasks and records them as "server stopping". Nothing resumes on its own.

## If you installed with a tool

The install guide lists one upgrade command per channel: `uv tool upgrade agentos`, `pipx upgrade agentos`, `brew upgrade agentos`, `npm update -g @sakha-ai/sakha`, or run `install.sh` again. These work once the release is published. The first release, v0.0.1, is not tagged yet, so until then you update from a checkout. After upgrading, stop and start the server:

```
agentos stop
agentos serve
```

## If you installed on a VPS from a checkout

The VPS runbook puts the code in `/opt/agentos` and runs it as a systemd service named `agentos`. To move to a newer commit, use the same three steps as the hand rollback in `docs/deploy/OPS.md`, with the commit you want, logged in as `ubuntu`:

```
cd /opt/agentos
sudo -u agentos git checkout --detach <the commit you want>
sudo -u agentos -H sh -c '~/.local/bin/uv sync --frozen'
sudo systemctl restart agentos
```

You fetch the new commit with `git` first. Check the checks on GitHub for that commit are green before you use it.

## Check it worked

```
agentos --version
agentos doctor
agentos status
```

On a VPS also run `sudo systemctl --no-pager status agentos` and read `journalctl -u agentos -n 100 --no-pager`.

## Roll back

Check out the previous commit with the same three steps and restart. The settings file has a layout version: a newer Sakha may write a file that an older Sakha refuses with "written by a newer AgentOS". If that happens, restore the backup of `config.toml` you took before updating.

## What is not automated

- There is no command that updates the code, and nothing checks for new releases for you.
- The design describes a timer that fetches `main` every ten minutes, checks that its tests passed on GitHub, and rolls back on failure. That code is not in the repository yet.
- Database and settings changes during an update are not shown to you. Read the changelog first, at [Changelog](/reference/changelog/).

:::note[Arrives with v0.0.1]
The first tagged release and the rename to `sakha` will change the install and upgrade commands. Until then, update from a checkout as above.
:::

## Next

Continue with [Back up and restore](/workflows/backup-restore/).
