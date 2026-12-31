---
title: "Install on a VPS"
description: "How the headless server is installed on a Linux machine as a locked-down service, with TLS in front when you need it."
---

A VPS is a rented Linux machine. Sakha runs there headless: no screen, started as a systemd service, reached only from your own devices. This page gives the shape of the install and the choices that matter. The full step-by-step runbook is `docs/deploy/QUICKSTART.md` in the repository.

## What the server allows

The server listens only on this machine, a Tailscale address (100.64.0.0/10) or a private network address. A public address is refused. The default is `127.0.0.1` on port 8765. You set `server.listen` in the settings file, never over the network. Because of this, the server never faces the internet by itself.

```text
your Mac / browser --(Tailscale or tunnel or nginx+TLS)--> server on the VPS
```

## Steps in outline

1. Create an Ubuntu 24.04 LTS machine with about 2 vCPU, 4 GB of memory and 30 GB of disk. Turn on daily snapshots so a bad command can be rolled back.
2. Install Tailscale and reach the box only through it. Close public SSH once it works.
3. Install `git`, `bubblewrap`, `socat`, `ripgrep` and Node 22. Ubuntu 24.04 blocks user namespaces by default, so give bubblewrap alone an AppArmor rule.
4. Create two users. `agentos` runs the server and cannot log in. `agentos-ops` may only check and restart the service.
5. Clone the code to `/opt/agentos`, then `uv sync --frozen` and `npm ci --ignore-scripts` in `srt-runner`.
6. Run `agentos setup` as the `agentos` user, and set `listen` in the `[server]` section to your Tailscale address.
7. Put the model key in a root-only file, `/etc/agentos/keys.env`, one `NAME=value` line per key. Give the box its own key with a low spending limit at the provider.
8. Install a systemd unit that runs `agentos serve --foreground` as `agentos`, with `NoNewPrivileges`, a read-only system and write access only to `/var/lib/agentos`.
9. Pair your Mac. See below.

## Data folder and the key

The service user's home is `/var/lib/agentos`. The settings file is `/var/lib/agentos/.agentos/config.toml`. The model key is not in it: a settings file that contains something that looks like a key is rejected. The key comes from the environment file above. See [Data folder](/files/data-folder/) and [Model key](/safety/model-key/).

## Pair your computer

On the server, as the `agentos` user:

```
agentos devices add mac --kind device
```

It prints a one-time code. On your Mac, run `agentos remote add` with the server address and type the code. Then `agentos remote run "say hello"` tests it. See [Pair a device](/workflows/pair-device/).

## nginx and TLS

If you want a public HTTPS address, put nginx on the same machine and proxy to `127.0.0.1:8765`. The repository has an example in `docs/deploy/nginx-sakha-proxy.conf`: it turns off buffering so live output streams, and allows long waits because approvals can take time. Get the certificate with certbot. Details are on [nginx and TLS](/networking/nginx-tls/) and the [hosting checklist](/safety/hosting-security-checklist/).

:::note[Arrives with v0.0.1]
A Docker install, a setting that tells the server its public web address, and a hosted address at access.sakha.dev are planned. Today the install is the host install above and you set up the web server yourself.
:::

## Day to day

Check it with `sudo systemctl --no-pager status agentos`, read logs with `journalctl -u agentos -n 100 --no-pager`, and restart with `sudo systemctl restart agentos`. A restart stops running tasks, and they are logged as "server stopping".

## Next

Continue with [First run](/get-started/first-run/).
