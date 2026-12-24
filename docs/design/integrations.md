# Integrations

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

### Connectors (steps 2 and 6, PLAN "Connectors and MCP (CONN)", draft waiting for the user)
- **A connector is a tool source.** Two kinds: any MCP server the user adds (the main way)
  and the first-party Google connectors (Gmail, Drive, Calendar). All off until added and
  enabled. Order: MCP client first, Google on top, the MCP server last.
- **One MCP client.** The hands client (`agentos.tools.mcpclient`) gains a transport
  interface; the message reader lives in `agentos.core.mcp` and is shared by the hands
  driver, connectors and the MCP server. No MCP package: our own client on the standard
  library, pydantic at the boundary and `httpx` for remote servers.
- **Adding a server:** `[connectors.mcp.<name>]` with `command` (a program and its
  arguments, never a shell line) or `url` (https only), `hosts`, `read`/`write` folders
  (inside `[files] allowed`), `secrets` (names only), `timeout_secs`, `trusted_tools`.
  `agentos connectors add` shows in plain words what will run, where, with which hosts and
  secrets, and asks.
- **Sandbox:** a stdio server runs only inside srt through the runner's long-running mode:
  scrubbed env plus its own secrets, writes only to `<home>/connectors/<name>/` and its
  listed folders, the shell's deny list unchanged, network only to its hosts (others asked
  live as NET). Fails closed. A remote server: its own host only, no redirects.
- **Launchers (`npx`, `uvx`, `docker run` ...):** exact version required, fetched once at
  `add` with only the registry host allowed, then run offline; no self-update.
- **Tools:** `External(<server>)`, named `<server>__<tool>`; names checked, descriptions and
  schemas capped and escaped; reviewed and fingerprinted before first use; a new or changed
  tool stays off until the user confirms it again.
- **Risk:** unknown servers ask on every call (GATE 2). Annotations like `readOnlyHint` are
  hints that can add a question, never remove one. A trusted server's tools run unasked only
  when they claim read-only and not destructive, or are listed in `trusted_tools`; names that
  read as send, delete, pay, share or credentials always ask.
- **Output:** untrusted data, text only, 16 KiB cap, escaped, redacted, in the
  untrusted-content tags; images and other content are named, never passed on.
- **Never:** `sampling`, `elicitation` or `roots` from a server (refused and audited); a
  server, a caller or the model approving anything, confirming a tool or editing trust.
- **Secrets:** keychain only; read when that server starts; only in that server's process
  env or its requests; in the `Redactor` at once; never in config, prompts, logs or audit.
- **Limits:** per-call timeout, 1 MiB message cap, no retries, kill switch
  (`/connectors stop`, `agentos connectors off --all`), Esc cancels a call.
- **Audit:** every call, start, stop, tool review or change, refused request, host asked.

#### Google connectors (first-party)
- Tools inside the agent, package `agentos.connectors`, enabled in
  `[connectors.google] enabled`. Their risk rules are AgentOS's own code, so their
  approvals can show exact recipients, bodies, guests and sharing. A Google MCP server can
  be added instead, as an ordinary outside server.
- **Sign-in:** the user's own Google OAuth client ("Desktop app", project "In production").
  PKCE `S256` and a random `state`, a one-shot listener on `127.0.0.1` or the final address
  pasted by hand. No Google library: `httpx` and the standard library.
- **Credentials:** client ID, client secret and refresh token in the keychain; the access
  token in memory only; all in the `Redactor` at once; never in a URL, log, audit event,
  prompt or screen.
- **Hosts:** `accounts.google.com` (browser), `oauth2.googleapis.com`,
  `gmail.googleapis.com`, `www.googleapis.com`. No redirects. Ids from the model are checked
  and path-escaped.
- **Scopes:** `gmail.modify`, `drive.readonly` + `drive.file`, `calendar.events`. Never
  `https://mail.google.com/` (permanent delete).
- **Risk:** asks every time for send, trash, share (public sharing marked), overwrite,
  events with guests, and every event change or deletion, standing orders included. What is
  approved is exactly what is sent. Approvals name items by what AgentOS fetched itself.
- **Data:** email, file and event text is untrusted data, and is sent to the user's model
  provider; `agentos connect google` says so before signing in.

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
