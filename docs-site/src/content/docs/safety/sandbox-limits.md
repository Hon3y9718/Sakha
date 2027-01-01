---
title: "Sandbox limits"
description: "What the shell sandbox stops, what it leaves open, and how macOS and Linux differ."
---

Every shell command Sakha runs goes through a sandbox first. The sandbox is a fence built by the operating system: the command can only read and write the places you allowed and can only reach the network hosts you allowed. The fence is strong but it is not magic. This page says what it blocks, what it does not block, and what is different on a Mac and on a Linux server.

The sandbox is Anthropic's open-source `srt` (sandbox-runtime), started through a small Node program in `srt-runner/`. If `srt` or something it needs is missing, Sakha refuses to run shell commands. It never falls back to running them with no fence.

## What it blocks

| Area | Rule |
|---|---|
| Reading | Your home folder is hidden. Only allowed folders, the run's own scratch folder, and read-only toolchain folders (`shell.read_only`, which defaults to `~/.cargo/bin` and `~/.rustup`) can be read. |
| Writing | Allowed folders and the run's scratch folder only. |
| Credentials | Credential folders in your home, such as `~/.aws`, `~/.config/gh` and `~/.npmrc`, are unreadable because the home is hidden. Inside allowed folders, `.env*`, `.ssh`, `.git/config`, keychain files and `.agentos-quarantine` are blocked too. Sakha's own data folder is hidden from commands. |
| Planting code | Writes to `.git`, shell start-up files, `.vscode`, `.idea` and similar names are blocked even inside an allowed folder, so a command cannot leave something that runs later. |
| Network | Nothing is reachable until a host is in `shell.allowed_domains`. A new host triggers a question that shows the exact `host:port`, for that run only, and no answer in time means no. |
| Your own machine | Loopback and private-network addresses cannot be allowed, even once. |
| Environment | Commands see only `PATH`, `HOME`, `LANG`, `TMPDIR`, a few git and cargo settings and the sandbox's proxy variables. No keys, no tokens. |
| Time and output | A command is killed after `shell.timeout_secs` and its whole process group goes with it. Output is capped for the model (`shell.output_cap_bytes`) and the full output goes to the audit log. |

Git commands cannot read `.git/config` inside the sandbox, because it can hold credentials. A git command that needs the repository's config will fail there.

## What it does not block

- **Changes inside allowed folders.** A command can edit or delete anything in a folder you allowed. This is why such commands ask first (tier 1 and up in [Risk tiers](/safety/risk-tiers/)).
- **Hosts you allowed.** Once a host is allowed, the command can send anything it can read to that host.
- **A fooled command line reader.** The risk reader decides only whether to ask. The sandbox is the boundary, so a line the reader gets wrong still cannot leave the fence.
- **Bugs in the sandbox itself.** `srt` is a research preview, and the version is pinned in `srt-runner/package-lock.json`.

Output from a command is treated as data. Instructions inside it are never obeyed as commands.

## macOS and Linux

| | macOS | Linux (a server) |
|---|---|---|
| Fence built with | `sandbox-exec` | `bubblewrap`, with `socat` and `ripgrep` helpers |
| Needs installing | Node.js | Node.js, `bubblewrap`, `socat`, `ripgrep` |
| Blocked read is reported by the sandbox | Yes | No. The runner reports it itself from the command's error lines. |
| Extra setup | None | Ubuntu 24.04 stops unprivileged user namespaces, so `bwrap` needs a narrow AppArmor rule. See [Install on a VPS](/get-started/install-vps/). |
| `sudo` inside the fence | Not possible | Not possible (no setuid in the sandbox's namespace) |

Sakha checks these tools at start-up and says what is missing. `agentos doctor` also reports the sandbox state.

## Where it is tested

- `tests/tools/test_shell_live.py` runs real commands in the real sandbox: it checks the home folder cannot be read, protected names are blocked, nothing outside allowed folders can be written, and the network is off. These tests run only when asked for.
- `tests/tools/test_runner.py` checks the runner protocol, timeouts and killing leftover processes.
- `tests/tools/test_agentos_home_refused.py` checks that Sakha's own data folder is out of reach of the file tools and the shell.

## Next

Continue with [Privacy and data](/safety/privacy-and-data/).
