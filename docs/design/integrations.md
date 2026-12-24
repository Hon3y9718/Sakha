# Integrations

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

### Connectors (steps 2 and 6, PLAN "Connectors and MCP (CONN)", draft waiting for the user)
- **A connector is a tool source.** Two kinds: any MCP server the user adds (the main way)
  and Google Workspace (Gmail, Drive, Calendar), which is just Google's own remote MCP servers
  added as configuration. All off until added and enabled. Order: MCP client first (stdio and
  streamable HTTP with OAuth), Google on top, the MCP server last.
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

#### Google Workspace: only through Google's MCP servers (decided 2026-12-24, GMCP)
**Rule: Google Workspace only through Google's MCP servers. Never call Workspace REST APIs.** No REST
fallback and no mixing. Replaces the first-party REST connectors of the earlier plan (CONN 25-47,
superseded). The earlier hand-written Gmail, Drive and Calendar tools and their `httpx` calls are
not built.

*Checked against Google's docs on 2026-12-24* (`developers.google.com/workspace/guides/configure-mcp-servers`
and the Gmail, Drive and Calendar MCP reference and setup pages; none showed a last-updated date).
Re-check before building; the spike records what the live servers say.
- **Endpoints:** `https://gmailmcp.googleapis.com/mcp/v1`, `https://drivemcp.googleapis.com/mcp/v1`,
  `https://calendarmcp.googleapis.com/mcp/v1`. Each also has a `/mcp/v1self` form that Google
  says is for hosts without MCP form elicitation, with a smaller tool list. Docs, Sheets and Tasks
  can be added later as configuration only.
- **Scopes (names Google lists):** Gmail `gmail.readonly`, `gmail.compose`, `gmail.modify`
  (`gmail.settings.basic` only for `create_filter`); Drive `drive.readonly`, `drive.file`;
  Calendar `calendar.calendarlist.readonly`, `calendar.events.freebusy`, `calendar.events.readonly`,
  `calendar.events`. Google does not map scopes to tools; the spike finds the narrowest set that
  runs the tools we enable. Start: Gmail readonly + compose, Drive readonly + file, Calendar
  events.
- **Tools (names only on the reference pages; read or write is our own reading):**
  - Gmail `/mcp/v1` (29): read: `get_draft get_message get_thread list_drafts list_filters list_labels search_threads`;
    write: `create_draft update_draft create_label update_label create_filter label_message label_thread unlabel_message unlabel_thread update_message_labels trash_message trash_thread untrash_message untrash_thread mark_message_spam mark_thread_spam unmark_message_spam unmark_thread_spam apply_sensitive_message_label apply_sensitive_thread_label send_message forward reply`.
  - Drive `/mcp/v1` (18): read: `download_file_content get_file_metadata get_file_permissions get_shared_drive_metadata list_file_revisions list_recent_files list_shared_drives read_file_content search_files`;
    write: `create_file copy_file update_file upload_file_revision add_comment_reply resolve_comment_thread request_access share_file trash_file`.
  - Calendar `/mcp/v1` (9): read: `get_event list_calendars list_events search_events suggest_time`;
    write: `create_event update_event respond_to_event delete_event`.
  - The `v1self` lists are subsets: Gmail's lacks `send_message`, `forward`, `reply` and the spam and label tools; Drive's lacks `add_comment_reply`, `request_access`, `resolve_comment_thread`, `share_file`; Calendar's lacks `delete_event`.
- **Generic client, Google is only config.** One MCP client module serves every MCP server:
  stdio (local, such as cua-driver later) and streamable HTTP with OAuth (remote, such as
  Google). `[connectors.mcp.google_gmail]` and so on hold a `url` (https, one host, no
  redirects), the scopes, the secret names and the tool classification. No Google-specific code
  path in the client.
- **Elicitation:** AgentOS refuses `elicitation`, `sampling` and `roots` from any server (invariant
  8). Google's `/mcp/v1` asks the user for sensitive actions through form elicitation, so AgentOS
  uses the `/mcp/v1self` forms first; the spike confirms which tools each leaves us. If `delete_event`
  is needed it is a decision for the user (it exists only at `/mcp/v1`).
- **Auth, each user brings their own OAuth client.** In Google Cloud: enable the APIs and the
  Workspace MCP services; OAuth consent screen; client tick **"Use this client for an AI-powered
  agent"** (Google's wording; no field is called `is_agentic` on the pages); Google's pages make a
  Web application client the default and also allow Desktop, and the wizard prefers Desktop with the
  loopback redirect, which the spike confirms. Publish the app **"In production"** (Testing tokens
  expire after 7 days; Google's pages do not state a publishing requirement, this is our own
  finding from OAuth in general). Sign-in: PKCE `S256`, random `state`, one-shot listener on
  `127.0.0.1` or the pasted address; request `access_type=offline` so the refresh token lasts.
  Narrowest scopes. The client secret and refresh token go only in the secret store (keychain),
  are in the `Redactor` at once, and never in config, logs, audit, prompts or test fixtures; the
  access token is memory only.
- **Hosts allowed:** `accounts.google.com`, `oauth2.googleapis.com`, the three MCP hosts above.
  No Workspace REST host (`gmail.googleapis.com`, `www.googleapis.com`, `drive.googleapis.com`,
  `calendar.googleapis.com`...); a test scans the code and fixtures for them.
- **Trust:**
  - All MCP tool output is untrusted data, like web content: text only, labelled as external,
    capped, escaped, redacted. Nothing an MCP server returns can approve, deny or change an
    approval (invariant 8).
  - Every Google tool is classified read or write in AgentOS's own table. A tool not in the table,
    or new, is write (risky, asks every time) until classified; the server's tool list and hints
    never lower a risk.
  - Every write goes through the gate and the audit log, standing orders included.
  - **Exposed in v1 (our choice, from the owner's list of writes):** Gmail read and drafts
    (`create_draft`, `update_draft`; labels not exposed yet); Calendar read plus create and update
    event (delete needs the decision above); Drive read plus `create_file`, `upload_file_revision`
    and `copy_file`. Not registered even if the server lists them: `send_message`, `forward`,
    `reply`, `share_file`, `trash_file`, `request_access`, `add_comment_reply`. The owner can allow
    one later by config, and it still asks every time.
- **Gmail: drafts only.** AgentOS creates drafts; the user sends. "Open draft in Gmail" is the
  handoff. This is **our policy**, not a limit of Google's servers (which list `send_message`,
  `forward` and `reply`). No sending feature and no workaround.
- **Data kept from Google:** anything stored that is derived from Google data (summaries,
  embeddings, caches, memory notes) carries a source tag and a 30-day time to live. The store
  enforces it on read and deletes on a schedule, including after a restart. Raw Google content is
  not stored unless a feature needs it.
- **Quotas:** Google's rate-limit errors get a backoff and a plain message. A write is never
  retried automatically (no double write); a read may be.
- **Connect, disconnect:** `agentos connect google` (wizard, PLAN GMCP, WIZ plan): explains what it
  needs; links Google's "Quick setup for personal use"
  (`developers.google.com/workspace/guides/configure-mcp-servers#quick-setup`) and falls back to
  the manual steps; takes the client ID and secret through a hidden prompt into the secret store;
  runs the browser sign-in; checks each server (lists tools, one read call, shows the result);
  prints exactly which scopes were granted. On a headless VPS: sign in on another machine and move
  the token, or use an SSH port forward (both documented in `deployment.md`). `agentos disconnect
  google` deletes the tokens and revokes them at Google. `agentos connect drive-folder` and
  `agentos connect calendar-ical` stay as options with no OAuth that never touch Google's APIs.
- **Known limitations (also in the README):** no sending, replying or forwarding email through
  AgentOS (our choice; Google's servers can); Gmail attachment download is not in Gmail's tool list;
  Drive can share, trash and copy at Google but AgentOS does not expose share or trash in v1, and
  has no explicit move or rename tool to rely on; everything depends on Google's hosted servers
  being up. The Google Workspace CLI (`gwscli`, mentioned on Google's pages) is a possible later
  option, not planned.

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
