# Installing Sakha

Sakha needs Python 3.14 or newer; `uv` installs it for you. Node is needed for the shell tool; on Linux the shell sandbox also needs `bubblewrap`, `socat` and `ripgrep` (`sakha doctor` tells you what is missing). macOS (arm64, x86_64) and Linux (x86_64, arm64) only.

## Ways to install
- Script: `curl -fsSL https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh | sh`. To read it first, download it with `-o install.sh`, read it, then `sh install.sh`. It installs `uv` if missing, checks the wheel against `SHA256SUMS`, installs under `~/.local` and never uses `sudo`.
- uv: `uv tool install sakha`. pipx: `pipx install sakha`.
- Homebrew: run `brew trust Sakha-AI/sakha` once, then `brew install Sakha-AI/sakha/sakha`. The formula installs `python@3.14` for Sakha to run on.
- npm: `npm i -g @sakha-ai/sakha` (a small launcher that installs the checked release with `uv`).

(The command and package names change to `sakha` with the rename step.)

## Docker (headless server)
For a shared server or a machine where you want to decide exactly what Sakha can reach. It needs Docker with the compose plugin and a clone of this repository. The image is built on your machine (nothing is pulled from a Sakha registry).
1. Run it from the repository folder (the seccomp profile path is relative): `docker compose up -d --build` starts the server. Data (config, audit log, tasks, workspace) lives in the named volume `sakha-data`; nothing else on the host is touched and no host folder is shared by default. On the first start the server grants the workspace `/data/Sakha` (the shell starts there), and because the server's default `scope` is `home`, the agent can read and write under `/data`; the Sakha folder `/data/.sakha` (config, audit log, keys, grants) stays off limits to it.
2. Keys: make `./sakha.env` next to `compose.yaml` (`chmod 600 sakha.env`) with lines such as `OPENAI_API_KEY=...` for the key names your config uses. Never put a key in `compose.yaml`. Docker secrets are not read yet.
3. Pair a device: `docker exec -it sakha-server sakha devices add NAME`.
4. The server is published on `127.0.0.1:8765` only. Reach it through an SSH tunnel or Tailscale, never by opening a port.
5. Give it a folder: add a line under `volumes:` in `compose.yaml`, for example `/home/you/projects:/mnt/projects:ro` (use `:rw` to let it write; `chown` the folder to uid 10001 for that). The folder-grant rules for mounts arrive in a later item.
6. Update: `git pull`, then `docker compose up -d --build`. Remove the container: `docker compose down`; remove all data too: `docker volume rm sakha-data`.

Do not change `[server] port` in the config: compose publishes 8765. Check: `docker exec sakha-server sakha --version`. The container runs as user 10001, with a read-only root filesystem, all capabilities dropped, a seccomp profile that allows only what the shell sandbox needs, and memory and process limits. Anyone in the `docker` group is root on the host; keep that group small.

Host or Docker: pick the host install (above) to let Sakha use your whole account on a machine that is only yours, or on a Mac. Pick Docker on a shared server, or to limit it to its own volume and the folders you mount.

## Update and remove
To wipe Sakha completely and try it again from scratch, see `docs/testing-by-hand.md`.

`uv tool upgrade sakha`, `pipx upgrade sakha`, `brew upgrade sakha`, `npm update -g @sakha-ai/sakha`, or run `install.sh` again. `sakha uninstall` prints the matching remove command for how you installed it and removes your data only when you say yes.

## Check it worked
`sakha --version` prints the release version, and `sakha doctor` finds the shell runner.

## Verify a download
Every release file has a build attestation: `gh attestation verify <file> --repo Sakha-AI/Sakha`.

What this does and does not prove:
- `SHA256SUMS` protects against a damaged download, not a compromised release: the checksums come from the same place as the files.
- `install.sh` does not verify attestations; `gh attestation verify` above is the manual check.
- The npm launcher runs an `sakha` that is already on your PATH before it installs anything, and it only downloads from `https://` or `file://` addresses.

Upgrading from the old name: see `docs/upgrading.md`.
