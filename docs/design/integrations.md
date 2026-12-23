# Integrations

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

### Other agents calling AgentOS (MCP server + HTTP API)
- MCP server exposes high-level tools only: `run_task`, `task_status`, `list_tasks`,
  `cancel_task`. Never raw shell, file or hands access. Every call goes through the
  agent, permission gate and audit log, with the caller recorded as the actor.
- Local MCP over stdio. Remote MCP and the HTTP API need per-client tokens that can be
  revoked, plus TLS or a private tunnel.
- Approvals for these tasks go to the user (invariant 8), never back to the caller.
- Proposed for step 6 (PLAN section MCP, decisions D1-D9 waiting for the user):
  - stdio first; the caller starts `agentos mcp` and proves who it is with a per-caller
    token (`agentos mcp callers add|list|revoke`, only a hash stored).
  - A caller sees and cancels only the tasks it started. Each `run_task` asks the user
    before the agent starts (invariant 1), then runs exactly like a chat task.
  - The server has no screen: a risky step waits in a waiting-approvals table in the
    database, answered from the open chat now and from desktop or phone later; no answer
    in time, or no chat open, is "no". Residual risk: a same-login program with a shell
    could open the chat and answer; desktop notifications and the phone close this.
  - No new package: a small JSON-RPC reader with pydantic at the boundary.

### AgentOS using tools from other MCP servers
- Proposed for step 6 wave 3. Each server is listed in `[mcp.servers.<name>]`, off until
  enabled, and runs inside the `srt` sandbox through the runner (scrubbed env plus its own
  listed secrets, network only to its listed domains).
- Its tools are `External(<server>)`, named `<server>__<tool>`, and ask every time until the
  user trusts the server (GATE 2). Results are untrusted data (AG 9).
- Tool names, descriptions and schemas are escaped, capped and fingerprinted; a changed tool
  stays off until the user looks again. Server requests back (`sampling`, `elicitation`,
  `roots`) are refused.

### AgentOS delegating to coding agents
Coding agents (Claude Code, Codex, others) run as sub-agents for coding tasks, for
example "fix the failing build in my website repo".
- **Discovery:** detect known agents on PATH (`claude`, `codex`). Each is configured in
  `[coding_agents]` with its command and non-interactive mode. Disabled until the user
  enables it.
- **Approval, every time:** each delegation needs explicit approval showing the agent,
  project folder, branch, full prompt (unabridged) and limits. No "approve for
  session". Standing orders can propose a delegation but never run one without approval.
- **Folders:** only project folders listed in config. Must be a git repo. Never the home
  folder or `~/.agentos`.
- **Isolation:** work happens in a new git worktree on branch `agentos/<task-id>`. Never
  on the user's current branch. The coding agent never pushes, merges or deletes
  branches. AgentOS shows the diff, and the user decides whether to merge.
- **Sandbox:** the coding agent runs inside `srt`. Write access only to the worktree and
  the agent's own config folder. Network only to that agent's model API domains, plus
  any domains the user adds for that delegation.
- **Agent permissions:** use the agent's non-interactive mode with its own sandbox and
  permission checks on. Never pass bypass flags (for example
  `--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`).
- **Credentials:** the coding agent uses its own login. AgentOS never passes its own
  secrets. Scrubbed env, same as the shell tool.
- **Limits:** timeout, max turns and cancel (kills the process group). Ctrl-C or a
  cancel from the phone stops it.
- **Results:** summary and diff to the user; full transcript to the audit log. Agent
  output is untrusted data.
- Coding agents count as external tools: risky by default (see `docs/DECISIONS.md`).
