# Headless deployment (VPS)

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

- **Default: a dedicated VPS, no container**, so AgentOS can fully use the machine.
  - Run as a dedicated non-root user.
  - Root only through a short sudo allowlist (for example `systemctl restart agentos-*`,
    `apt install`). Every sudo command still needs approval.
  - Shell commands use the same tiers and sandbox as on macOS.
  - Keep VPS snapshots or backups so a bad command can be rolled back.
- **Shared server** (other apps or data on it): run AgentOS in a container, or use a
  separate VPS.
- Credentials live in the AgentOS secret store, never in the env of shell commands, and
  are never readable by sandboxed commands. The AgentOS process may read keys from its
  own env as a fallback when no keychain exists (the VPS); the shell env is always scrubbed.
- The API is never exposed without auth and TLS. Prefer a private tunnel (for example
  Tailscale).
- Standing orders (step 3, PLAN SCHED) will run in the server process from step 4, with the
  same scheduler as the chat. Until a phone approver exists, every risky call in an order run
  on the server is denied as "no approver"; nothing is approved by waiting.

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
- Agents never get the VPS login, SSH access, the cloud console or the keys used on the VPS. Setup
  and live checks (items 58, 76, 94) are a runbook: exact commands the owner pastes in their own
  SSH session, the expected output, and what to paste back if a step fails (keys removed first).
- On Ubuntu the sandbox may need bubblewrap allowed to create user namespaces; the narrowest change
  (an AppArmor rule for bubblewrap only) is recommended (Q11b, item 58, after CI item 43).
