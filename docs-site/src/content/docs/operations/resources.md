---
title: "Resources"
description: "What machine Sakha needs: what the project states, and what it does not know yet."
---

Sakha is a small Python program. It does not run an AI model itself: the model runs at a provider you choose (or locally with Ollama), so Sakha's own needs are modest. This page lists what the repository states about the machine, and says plainly where it gives no number.

## What is stated

**Software**

- Python 3.14 or newer. `uv` installs it for you.
- Node, for the shell tool's runner.
- macOS (Apple silicon or Intel) or Linux (x86_64 or arm64). Windows is not supported.
- On Linux, the shell sandbox also needs `bubblewrap`, `socat` and `ripgrep`. `agentos doctor` tells you what is missing.
- A model key from a provider, or a local Ollama. The machine needs network access to that provider.

See [Install on a Mac](/get-started/install-mac/) and [Install on a VPS](/get-started/install-vps/).

**The hosted setup the project uses**

The deployment notes describe one server that the project runs: Ubuntu 24.04 LTS, 2 vCPU, 4 GB of memory and a 30 GB disk, with daily disk snapshots. Treat this as one machine known to work, not as a minimum.

**Limits you can set**

| Setting | Default | Limits |
|---|---|---|
| `server.max_running_tasks` | 2 | Tasks the server runs at once |
| `server.max_tasks_per_client` | 2 | Tasks one connected program runs at once |
| `orders.max_parallel` | 2 | Standing-order runs at once |
| `shell.timeout_secs` | see the [Settings reference](/reference/settings/) | Seconds a shell command may run |
| `shell.output_cap_bytes` | see the reference | Output kept from one command |
| `files.max_read_bytes` | see the reference | Bytes one file read returns |

Fewer parallel tasks means less memory and CPU at once.

## What grows on disk

Everything Sakha writes is in its data folder (`~/.agentos/` by default) and in the state folders of connectors.

- The database `agentos.db` holds the audit log, task records and logs. Log rows older than 30 days, or beyond the newest 200,000, are deleted at startup. The audit log is kept, so it only grows.
- Installed skills, the config file, input history and the server's log file.
- Connector state, one folder per connector.

## What is not known

The repository does not state a minimum amount of memory, a disk size per task or how many tasks one machine can serve. It also has no measured figures for how large the audit log grows over a month. If you run it on a small machine, start with the defaults, watch `agentos monitor` and the size of the data folder, and lower the parallel-task settings if the machine struggles. Report what you find so this page can give real numbers.

## Next

Continue with [Cost control](/operations/cost-control/).
