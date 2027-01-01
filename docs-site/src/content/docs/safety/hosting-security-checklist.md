---
title: "Hosting security checklist"
description: "A checklist to run before and after putting Sakha on a server you rent."
---

A server that runs Sakha holds your model key and can run commands, so it deserves more care than a laptop. This page is a checklist. Go through it once when you set the server up and again after any big change. The full install steps are in [Install on a VPS](/get-started/install-vps/). The reasons behind each item are in `docs/design/deployment.md`.

## Network

- [ ] **No open inbound ports.** In your cloud firewall (on AWS, the security group) add no inbound rule. Allow SSH (port 22) from your own address only until your private network is working, then delete that rule too.
- [ ] **Reach the box over a private network.** The guide uses Tailscale. The server listens on `server.listen`, which accepts only a loopback address, a Tailscale address (100.64.0.0/10) or a private-network address. A public address, `0.0.0.0`, `::` or a hostname is refused at start-up.
- [ ] **Never expose port 8765.** That is the default `server.port`. Do not forward it, open it in a firewall or put it on a public address.
- [ ] **Plain http only on private networks.** `agentos remote add` accepts a plain `http` address only for loopback, Tailscale and private ranges.
- [ ] **SSH by key only.** Use your own key pair. Do not reuse a key you made for someone else's temporary access, and delete any temporary admin user when setup is done.

## Accounts

- [ ] **A non-root user for Sakha.** The guide makes a system user named `agentos` with no login shell. `agentos serve` refuses to run as root.
- [ ] **A separate, limited login for day-to-day checks.** The guide makes `agentos-ops`, which may run only `systemctl restart agentos` and `systemctl --no-pager status agentos` through sudo, and reads logs through the journal group. It cannot read Sakha's files or keys. The `--no-pager` matters: a pager running as root can start a shell.
- [ ] **No sudo for the agent.** Sakha never gets root. The shell sandbox cannot use `sudo` anyway.
- [ ] **One service user per deployment.** If two Sakha servers share a machine, give each its own user and data folder so one cannot read the other.
- [ ] **A dedicated machine, or a container, if the box is shared.** By default the agent may use the service user's home folder. Do not put other people's data there.

## Keys and data

- [ ] **Keys in a root-only file.** Keep model keys in a file that only root can read (mode 600), handed to the service by systemd. Never in the settings file, a chat, a command line or a screenshot. See [The model key](/safety/model-key/).
- [ ] **A key with a low spending limit** made just for this server, at the provider.
- [ ] **A daily limit in Sakha.** Set `server.daily_token_budget` (on by default) and, if prices are known, `server.daily_spend_limit_usd`.
- [ ] **Backups.** Keep daily disk snapshots so a bad command can be rolled back.
- [ ] **Pair only devices you own**, and revoke lost ones with `agentos devices revoke NAME`.

## Sandbox

- [ ] **Install the sandbox tools:** `git`, `bubblewrap`, `socat`, `ripgrep` and Node.js. Sakha refuses to run shell commands without them.
- [ ] **Allow user namespaces for `bwrap` only.** Ubuntu 24.04 blocks them by default. The guide adds an AppArmor rule for `/usr/bin/bwrap` alone, not a machine-wide switch.
- [ ] **Do not add `RestrictNamespaces=`** to the service unit, because the sandbox needs namespaces.
- [ ] **Keep the service hardened.** The guide's unit sets `NoNewPrivileges`, `ProtectSystem=strict`, a single writable folder and a private temporary folder.

## Outbound

- [ ] **Know what the box may reach.** The guide lists the only hosts the install needs: package mirrors, Tailscale, nodejs.org, astral.sh, github.com, the npm registry and your model provider.
- [ ] **Leave `shell.allowed_domains` empty** unless you need a host. Each new host is a question to you.

## Updates

- [ ] **Update from green commits only.** The design's updater takes only fast-forward commits of `main` whose checks passed, and rolls back if the service does not come up. It is planned, so until it lands, update by hand and read what you pull.

:::note[Arrives with v0.0.1]
A public address with a web name behind nginx and a certificate is planned for people who want to reach the server from any browser. The nginx files in `docs/deploy/` limit request size to 1 MB, slow down pairing and sign-in guesses to 10 a minute per address, send a strict-transport header and hide the server version. Until that merges, use the private network.
:::

## Next

Continue with [The model key](/safety/model-key/).
