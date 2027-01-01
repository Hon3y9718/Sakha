---
title: "Troubleshooting"
description: "Common problems listed by what you see, why they happen and how to fix them."
---

Find the message or symptom you see, read why it happens, then follow the fix. Quoted messages are copied from the code. For any setup problem, run `agentos doctor` first: it checks the setup and says what to run to fix each problem.

## "No folder is allowed yet, so file and shell calls are refused"

**Why:** Sakha starts with no folder it may use. The file tools and the shell both need one, so they refuse until you allow a folder.

**Fix:** In the chat type `/folders`, or list folders under `[files] allowed` in `config.toml`.

:::note[Arrives with v0.0.1]
A terminal command to add and list allowed folders, and a default workspace folder, arrive with the folder access update.
:::

## The browser shows HTTP 421

**Why:** The web guard refuses any request whose `Host` is not exactly the address and port the server listens on. This blocks DNS rebinding, a trick where a hostile web page points its own name at your server. A request with no host, or with two, is refused too. The refusal is logged with the address and the reason `host`.

**Fix:**
1. Run `agentos status` to see where the server listens.
2. Open exactly that address and port, not another name or another address of the machine.
3. If the server listens on loopback, `localhost` and `127.0.0.1` both work. Through an SSH tunnel, forward the same port and open `127.0.0.1` with it.

## The server keeps restarting and never stays up

**Why:** `agentos serve` needs the model key to start. With nobody at a terminal to ask, it exits with a message that says the key "was not found" and lists the steps. A service manager set to restart on failure (the VPS guide uses `Restart=on-failure`) turns that into a loop. Two other start-up refusals look the same: "agentos serve will not run as root", and "cannot listen on" an address that is not loopback, Tailscale or private.

**Fix:**
1. Read the reason: `journalctl -u agentos -n 50 --no-pager`.
2. Put the key in the root-only key file that the service reads, under the right variable name (see [The model key](/safety/model-key/)).
3. Restart: `sudo systemctl restart agentos`.

## "the sandbox did not use the run's TMPDIR"

**Why:** Before each command, the shell runner checks inside the sandbox that `$TMPDIR` is the run's own scratch folder. If the sandbox program changes how it sets that variable, for example after an upgrade, the check fails and the run stops instead of using a wrong temporary folder.

**Fix:** This is a fail-safe, not a setting. Note the sandbox version, run `agentos doctor` and report it. Do not work around it. Checking this variable is on the design's list of things to re-check when the sandbox version changes.

Related: if a command cannot make a temporary file, use `mktemp "$TMPDIR/name.XXXX"`. On a Mac, bare `mktemp` ignores `TMPDIR` and fails inside the sandbox.

## The shell sandbox will not start on Ubuntu

**Why:** The Linux sandbox uses `bubblewrap`, which needs to create user namespaces. Ubuntu 24.04 blocks that by default through AppArmor. Sakha then refuses to run shell commands rather than run them with no sandbox.

**Fix:**
1. Install `git`, `bubblewrap`, `socat`, `ripgrep` and Node.js.
2. Add the narrow AppArmor rule from the VPS guide. It lets `/usr/bin/bwrap` alone use user namespaces. Reload it with `apparmor_parser -r`.
3. Test: `bwrap --unshare-user --ro-bind / / true && echo ok` should print `ok`.
4. Do not add `RestrictNamespaces=` to the service unit.

On Linux the sandbox does not report a blocked read itself. Sakha's runner reports it from the command's error lines.

## A git command fails inside the sandbox

**Why:** Git cannot read `.git/config` inside the sandbox, because that file can hold credentials. A command that needs the repository's config fails there.

**Fix:** Use read commands that do not need it, such as `git status`, or run that command yourself outside Sakha.

## Cloudflare: the docs site certificate never issues

**Why:** If the DNS record for the docs name goes through Cloudflare's orange-cloud proxy, GitHub cannot prove the name is yours and never issues the certificate.

**Fix:** Set the record's proxy status to "DNS only" (grey cloud), as `docs/deploy/DOCS-SITE.md` says, and wait for the certificate.

:::note[Arrives with v0.0.1]
The same DNS-only rule applies to a server's own web name when its certificate is issued with certbot. A container install is also planned. Their fixes will be added here when they merge.
:::

## A test that passes alone fails on a busy machine

**Why:** Some timing tests, such as the chat app's queued-message test in `tests/cli/test_app.py`, failed once under heavy parallel load and passed on a rerun. The project notes record it as a load-related flake.

**Fix:** Rerun only the failing test. If it passes alone, it was timing. If it fails alone, it is a real bug: report it with the output.

## Next

Continue with [FAQ](/reference/faq/).
