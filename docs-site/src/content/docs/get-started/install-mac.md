---
title: "Install on a Mac"
description: "Every install route for a Mac or Linux machine, which of them are published yet, and how to check and remove it."
---

Sakha needs Python 3.14 or newer, and `uv` installs it for you. It supports macOS (arm64, x86_64) and Linux (x86_64, arm64). The shell tool needs Node, and on Linux the sandbox also needs `bubblewrap`, `socat` and `ripgrep`. After installing, `agentos doctor` tells you what is missing.

## Which routes exist yet

All four channels are written, tested and merged. None is published: the first release, v0.0.1, has not been tagged, so the commands below only work once it is. Until then, install from a checkout of the code.

| Channel | Command | Published |
|---|---|---|
| Script | `curl -fsSL https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh \| sh` | Not yet |
| uv | `uv tool install agentos` | Not yet |
| pipx | `pipx install agentos` | Not yet |
| Homebrew | `brew install Sakha-AI/sakha/agentos` | Not yet |
| npm | `npm i -g @sakha-ai/sakha` | Not yet |

## From a checkout (works today)

```
git clone https://github.com/Hon3y9718/Sakha.git
cd Sakha
uv sync
cd srt-runner && npm ci --ignore-scripts
```

Then run commands as `uv run agentos`. The `srt-runner` folder holds the shell sandbox runner.

## The script, in detail

To read the script before it runs, download it with `-o install.sh`, read it, then run `sh install.sh`. It installs `uv` if missing, checks the wheel against `SHA256SUMS`, installs under `~/.local`, and never uses `sudo`.

## Check it worked

```
agentos --version
agentos doctor
```

`--version` prints the release version. `doctor` finds the shell runner and lists any missing step.

## Update and remove

```
uv tool upgrade agentos
agentos uninstall
```

`agentos uninstall` prints the remove command that matches how you installed it, and removes your data only when you say yes. Use `pipx upgrade agentos`, `brew upgrade agentos` or `npm update -g @sakha-ai/sakha` for the other channels. See [Uninstall](/usage/uninstall/).

## Verify a download

Every release file has a build attestation: `gh attestation verify <file> --repo Sakha-AI/Sakha`. The checksums protect against a damaged download, not a compromised release, because they come from the same place as the files.

:::note[Arrives with v0.0.1]
The command and package change from `agentos` to `sakha` with the rename, so install and run commands will use the new name.
:::

## Next

Continue with [Install on a VPS](/get-started/install-vps/).
