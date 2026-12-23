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
