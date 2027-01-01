---
title: "Update"
description: "Move to a newer version on your computer or your server, and go back if needed."
---

Updating Sakha means installing a newer release in the same way you installed it. Sakha never updates itself on your computer. On a server the repository does not yet ship an automatic updater, so updating is a manual job. This page says what is supported and what is left to you.

## Before you update

1. Check what you run: `agentos --version`.
2. Let running tasks finish, and stop the server if one runs: `agentos stop`.
3. Your data, config and keys are in your data folder and keychain, not in the program, so a program update leaves them alone. If you want a safety copy, copy the data folder first, or see [Backup and restore](/workflows/backup-restore/).

## On your own computer

Use the command that matches how you installed:

| You installed with | Update with |
|---|---|
| The install script | Run `install.sh` again |
| `uv` | `uv tool upgrade agentos` |
| `pipx` | `pipx upgrade agentos` |
| Homebrew | `brew upgrade agentos` |
| npm | `npm update -g @sakha-ai/sakha` |

These install channels are prepared in the repository. They work once the release is published, so a channel that is not published yet will not find a newer version. See [Install on a Mac](/get-started/install-mac/).

Afterwards:

```
agentos --version
agentos doctor
agentos serve
```

`agentos doctor` checks that the sandbox and other setup parts still work. If you use the server, start it again.

## On a server

The server install is a git checkout of the project run by a service, as set up in [Install on a VPS](/get-started/install-vps/). The repository documents only the steps for moving to an earlier commit (rolling back). Moving forward uses the same kind of steps, but no update procedure is written down, so treat this as a guide and not a tested recipe. As the service's admin user, in the project folder:

1. Fetch the commit you want and check it out.
2. Install the exact locked versions of the packages (`uv sync --frozen`).
3. Restart the service: `sudo systemctl restart agentos`. Running tasks stop and are logged as "server stopping".

Then check:

```
agentos status
agentos monitor
```

`agentos status` says the server runs and which version. `agentos monitor` shows that tasks, the sandbox and errors look normal; see [Monitoring](/operations/monitoring/).

## Roll back

The design for a future automatic updater keeps the last good commit in `/var/lib/agentos/deploy/previous`. The deployment notes describe rolling back by checking out that commit, running `uv sync --frozen` and restarting the service. Before any updater exists, use `git log --oneline -5` and check out the commit you want. If the whole machine is broken, restore your last snapshot from the cloud console.

## What is not built

- An automatic updater that pulls new commits on a timer and restarts the service is designed in the deployment notes, but it is not in the repository yet. Do not expect a server to update itself.
- A command such as `agentos update` does not exist.

:::note[Arrives with v0.0.1]
The first published release and the rename to `sakha` change the package and command names, and the update commands in the table above change with them. Until then, use the names on this page.
:::

## Next

Continue with [Logs and the audit log](/operations/logs-and-audit-log/).
