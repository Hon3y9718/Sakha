# Installing Sakha

Sakha needs Python 3.14 or newer; `uv` installs it for you. Node is needed for the shell tool; on Linux the shell sandbox also needs `bubblewrap`, `socat` and `ripgrep` (`agentos doctor` tells you what is missing). macOS (arm64, x86_64) and Linux (x86_64, arm64) only.

## Ways to install
- Script: `curl -fsSL https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh | sh`. To read it first, download it with `-o install.sh`, read it, then `sh install.sh`. It installs `uv` if missing, checks the wheel against `SHA256SUMS`, installs under `~/.local` and never uses `sudo`.
- uv: `uv tool install agentos`. pipx: `pipx install agentos`.
- Homebrew: `brew install Sakha-AI/sakha/agentos`.
- npm: `npm i -g @sakha-ai/sakha` (a small launcher that installs the checked release with `uv`).

(The command and package names change to `sakha` with the rename step.)

## Update and remove
`uv tool upgrade agentos`, `pipx upgrade agentos`, `brew upgrade agentos`, `npm update -g @sakha-ai/sakha`, or run `install.sh` again. `agentos uninstall` prints the matching remove command for how you installed it and removes your data only when you say yes.

## Check it worked
`agentos --version` prints the release version, and `agentos doctor` finds the shell runner.

## Verify a download
Every release file has a build attestation: `gh attestation verify <file> --repo Sakha-AI/Sakha`.
