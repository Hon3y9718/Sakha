# Sakha launcher

    npm i -g @sakha-ai/sakha

The `sakha` command runs `agentos` if it is already on your PATH. If not, and `uv` is
installed, it downloads the release wheel from GitHub, checks its SHA-256 against the
release's `SHA256SUMS`, installs it with `uv tool install` and runs it. If the checksum
differs it installs nothing. Otherwise it tells you how to install `uv`.

It has no dependencies, no install scripts, and never uses `sudo`.
