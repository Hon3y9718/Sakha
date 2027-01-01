# Headless deployment (VPS)

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

- **Default: a dedicated VPS, no container**, so AgentOS can fully use the machine.
  - Run as a dedicated non-root user.
  - The agent never has root (SRV 33). A separate `agentos-ops` login, for the owner or the
    coordinator, may only run `systemctl restart agentos` and `systemctl --no-pager status agentos`
    through sudo (no pager, because a pager running as root can start a shell). Everything else
    is done as `ubuntu`.
  - Shell commands use the same tiers and sandbox as on macOS.
  - Keep VPS snapshots or backups so a bad command can be rolled back.
- **Docker** (headless, tested first, PLAN 29): `compose.yaml` and `Dockerfile` at the repo root,
  built locally. Both paths are supported; the host path above is for a machine that is only
  yours and for desktop mode, Docker for shared servers and least access.
  - Data in the named volume `agentos-data` at `/data` (home of the container user, uid 10001);
    no default mounts. A mounted folder is the only other place the agent can reach. First start:
    the workspace `/data/AgentOS` is granted and, with the server's default scope `home`, so is `/data`
    (minus `/data/.agentos`), so the agent has somewhere to work before any folder is mounted.
  - Hardening: read-only root with a tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, no
    privileged, no host network, no docker socket, memory and pids limits, a custom seccomp
    profile (`deploy/docker/seccomp.json`, allow by default with a deny list; the shell sandbox
    needs user namespaces).
  - Relaxed for the shell sandbox only, approved by the owner 2026-12-31 after the live test on
    the VPS: `apparmor=unconfined` (Docker's profile stops bubblewrap making `/` a slave mount),
    `systempaths=unconfined` (the masked `/proc` stops it mounting its own), and the runner allows
    unix sockets when `AGENTOS_IN_CONTAINER=1` (srt's socket filter needs CAP_SYS_ADMIN). No
    `cap_add`, no `privileged`, no Docker socket, seccomp never `unconfined`.
  - The server refuses 0.0.0.0, so the entrypoint sets `[server] listen` to the container's own
    private address on each start; compose publishes it on `127.0.0.1:8765` only, never 80/443.
  - Keys come through a `0600` env file (`agentos.env`); the app reads keys from the environment,
    not from `/run/secrets`. Container, network and volume names start with `agentos-`.
- **Shared server** (other apps or data on it): use the Docker path, or a separate VPS.
- Credentials live in the AgentOS secret store, never in the env of shell commands, and
  are never readable by sandboxed commands. The AgentOS process may read keys from its
  own env as a fallback when no keychain exists (the VPS); the shell env is always scrubbed.
- The API is never exposed without auth and TLS. Prefer a private tunnel (for example
  Tailscale).
- Standing orders (step 3, PLAN SCHED) run in the server process (PLAN 32, SSC), started and stopped
  with the server and using the same scheduler as the chat. A risky call in an order run is asked on
  the paired device (the agent is named `order <name>`); nothing is approved by waiting, and
  with no answer in the wait the call is denied.

## Step 4 plan (proposed 2026-12-23, see SRV and questions Q1-Q11 in docs/PLAN.md)
- `agentos serve` runs with no screen; devices pair with a one-time code printed on the server's
  console and get a token the server keeps only as a hash. Only `device` tokens (the user's desktop
  or phone) can answer approvals; `client` tokens (other programs) never can (invariant 8).
- Listens on 127.0.0.1 or a private address only (recommended: Tailscale); a public address is refused.
- `sudo` cannot work inside the srt sandbox (no setuid in its namespace), so the sudo allowlist above
  would mean running outside the sandbox. Recommended for step 4: no root for the agent; fixed admin
  actions, each approved, come later if wanted (Q6). The allowlist line above waits for that answer.
- No keychain on the VPS: recommended keys in a root-only file handed over by systemd's credentials
  feature, not the environment (Q5).
- Access (owner decision 2026-12-25, replaces "agents never get the VPS login"): the steps are a
  runbook the owner can run alone (`docs/deploy/QUICKSTART.md`). On the owner's one EC2 instance,
  the coordinator, and no other agent, may SSH in with its own key pair, made by the owner:
  - During setup it logs in as a temporary `setup-admin` with sudo. The owner deletes that user when
    setup is done (QUICKSTART step 12).
  - After setup it may only log in as `agentos-ops`, never as the runtime user `agentos`: a login as
    `agentos` could read the server's keys from its process.
  - It never gets the AWS keys or console. The owner types every model key and the Google OAuth
    secret on the box himself.
  - Nothing it can run there approves anything (invariant 8): pairing a device needs the `agentos`
    user, which `agentos-ops` cannot become.
  - Every command it runs is listed in `docs/deploy/OPS-LOG.md`, commands only and no secrets.
- On Ubuntu the sandbox may need bubblewrap allowed to create user namespaces; the narrowest change
  (an AppArmor rule for bubblewrap only) is recommended (Q11b, item 58, after CI item 43).
- Outbound allowlist (owner approved 2026-12-25). This is the full list; any other host needs the owner first:
  - Ubuntu's package mirrors (the EC2 regional mirror and `security.ubuntu.com`): system packages.
  - Tailscale's control and download hosts (`*.tailscale.com`, `pkgs.tailscale.com`, `login.tailscale.com`): the private network.
  - `nodejs.org`: Node 22 for the shell sandbox's runner.
  - `astral.sh`: the uv installer.
  - `github.com`: the AgentOS code, and the Python builds that uv downloads.
  - `registry.npmjs.org`: the runner's one npm package (srt).
  - `api.github.com`: whether CI passed on a commit, for the updater (item 162).
  - The model providers you configured, for example `api.openai.com` or `generativelanguage.googleapis.com`.
- Instance: Ubuntu 24.04 LTS, x86_64, 2 vCPU, 4 GB, 30 GB disk, no inbound ports. It is reached
  only through Tailscale; SSH from the owner's IP is allowed only until Tailscale is up. Daily EBS
  snapshots.
- Google sign-in on the box: Google sends the browser back to a `127.0.0.1` address, which reaches
  the box through an SSH port-forward over Tailscale. This is used instead of a Tailscale HTTPS name
  because it publishes nothing and keeps the Google client a loopback one.

## Continuous deployment (item 162, pull model, proposed 2026-12-25)
The box updates itself from `main`. GitHub never reaches the box, and GitHub holds no deploy secret.
- `agentos-update.timer` runs `agentos-update.service` every 10 minutes, as root.
- The update script:
  1. Fetches `main` over HTTPS as `agentos`. The repository is public, so no key is needed. If it
     ever becomes private, a read-only deploy key that only the box holds is used.
  2. Stops unless the new commit is a fast-forward of the running one.
  3. Stops unless GitHub's checks on that commit (`Python checks (ubuntu-latest)` and
     `Build and check the package`) are green. It asks GitHub's public API, without a token.
  4. Saves the running commit in `/var/lib/agentos/deploy/previous`, checks out the new one and
     runs `uv sync --frozen`.
  5. Runs `agentos serve --check` (item 76) and restarts the service.
  6. If the check fails, or the service is not active 30 seconds later, it checks out the previous
     commit, syncs and restarts again.
  7. Writes one journal line per run: old commit, new commit, and updated, skipped (and why) or
     rolled back.
- A restart stops running tasks, which are logged as "server stopping" (SRV 26). Nothing resumes on
  its own. The database only gains tables and columns, so a rollback still reads it.
- Push model, not used: a GitHub Actions job would SSH into the box with a stored private key.
  Pull is safer:
  - With push, anyone who can change a workflow or steal that GitHub secret gets a shell on the box
    holding the keys.
  - Push needs an inbound SSH path from GitHub's runners, so the box can no longer stay without
    open ports.
  - Push puts a deploy key in GitHub. With pull, GitHub holds nothing for the box, and the box
    trusts only green, fast-forward commits on `main`, which only the owner merges.

## What the agent may reach on the server (PLAN 25, proposed)
- Default: `[access] scope = "home"`: the service user's home, including its workspace `~/AgentOS/`, read and write, with nothing asked. The server owner narrows it in `config.toml` (never by chat, the API or `config set`) to `scope = "workspace"` or to a list of folders added with `agentos folders add`.
- "Full access" means these limits still hold and no setting lifts them: the shell stays inside the srt sandbox; the deny list (`.env*`, `.ssh`, `.git/config`, keychains, credentials) applies; risky actions need approval from a paired device (none paired means refused); no self-approval; everything audited.
- Never included: `/` and system folders, other users' homes, the AgentOS home and its credentials folder, `/var/lib/agentos` and the deploy files, `.ssh`, `.gnupg`, `.env*`, cloud credential folders, `sudo`.
- Recommended setup: a dedicated service user with no sudo and no other use, so its home holds only AgentOS's work.
