# Integrations

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

### Other agents calling AgentOS (MCP server + HTTP API)
- MCP server exposes high-level tools only: `run_task`, `task_status`, `list_tasks`,
  `cancel_task`. Never raw shell, file or hands access. Every call goes through the
  agent, permission gate and audit log, with the caller recorded as the actor.
- Local MCP over stdio. Remote MCP and the HTTP API need per-client tokens that can be
  revoked, plus TLS or a private tunnel.
- Approvals for these tasks go to the user (invariant 8), never back to the caller.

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

### Connectors: Gmail, Drive, Calendar (step 2, planned; PLAN "Connectors (CONN)")
- **Shape:** tools inside the agent, not a separate agent. Package `agentos.connectors`, outside
  core. Each connector is off until listed in `[connectors] google` and signed in.
- **Sign-in:** the user's own Google OAuth client ("Desktop app", project set to "In production",
  unverified is fine for one's own account). Authorization code with PKCE `S256` and a random
  `state`, redirect to a one-shot listener on `127.0.0.1`, or the final address pasted by hand
  when the browser is on another machine. No Google library: `httpx` and the standard library.
- **Credentials:** client ID, client secret and refresh token in the keychain (secret store); the
  access token in memory only. All three join the `Redactor` at once. Access token only in the
  `Authorization` header; refresh token and client secret only in the token request's form
  body. Never in a URL, log, audit event, prompt or screen.
- **Hosts:** `accounts.google.com` (browser), `oauth2.googleapis.com`, `gmail.googleapis.com`,
  `www.googleapis.com`. No redirects followed. Ids from the model are checked and path-escaped.
- **Scopes (proposed):** `gmail.modify`, `drive.readonly` + `drive.file`, `calendar.events`.
  Never `https://mail.google.com/` (permanent delete).
- **Risk:** asks every time for send, trash, share (public sharing marked), overwrite, events with
  guests, and every event change or deletion, standing orders included. What is approved is
  exactly what is sent: no "send this draft by id". Approvals name items by what AgentOS
  fetched itself, never by what the model claims.
- **Data:** email, file and event text is untrusted data to the model, and is sent to the user's
  model provider; `agentos connect` says so before signing in.
