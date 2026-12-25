# Integrations

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

### Connectors and outside MCP servers
- Moved to `docs/design/mcp.md` (the MCP client, Google through Google's MCP servers, elicitation, candidate servers).

### Other agents calling AgentOS (MCP server + HTTP API)
- MCP server exposes high-level tools only: `run_task`, `task_status`, `list_tasks`,
  `cancel_task`. Never raw shell, file, connector or hands access. Every call goes through
  the agent, permission gate and audit log, with the caller recorded as the actor.
- `agentos mcp` is a stdio bridge to the headless server's task API (step 4): a caller is a
  `client` token there (only a hash stored, revocable), sees and cancels only its own tasks,
  and every task it sends waits for the user's yes before it starts. Risky steps wait on the
  server's pending list and are answered only from the user's devices. Proposed; Q10 in the
  plan.
- Remote MCP and the HTTP API need per-client tokens that can be revoked, plus TLS or a
  private tunnel.
- Approvals for these tasks go to the user (invariant 8), never back to the caller.
  Residual risk: a same-login program on the Mac could open the approval dialog; the phone
  is the real fix.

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
- **Step 7 plan (proposed 2026-12-23, DELEG in `docs/PLAN.md`, waiting for the user):** three
  points above may change with the user's answers. Isolation: a separate local copy instead of
  a worktree, because a worktree shares the user's `.git` and the agent could plant a hook
  there. Agent sandbox: srt stays the outer wall; the agent's own sandbox stays on only if it
  runs nested inside srt on macOS (the spike checks). Credentials: a config folder used only
  for delegated runs, logged into once by the user, so the sandbox never exposes the agent's
  normal folder. Nothing here is built until the user approves.
