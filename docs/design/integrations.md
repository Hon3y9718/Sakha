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
- **Folders:** any git repository inside the `[files] allowed` folders (one list of places).
  Must be the top of the repository with a real `.git` folder. Never the home folder or
  `~/.agentos`, or a folder holding either.
- **Isolation:** work happens in a separate local copy (`git clone --no-local --no-checkout`,
  then a checkout with hooks off) in a private temporary folder, not a worktree: a worktree
  shares the user's `.git`, where the agent could plant a hook. At the end AgentOS fetches only
  the branch `agentos/<task-id>` into the user's repository without checking it out, then
  deletes the copy. The coding agent never pushes, merges or deletes branches. AgentOS shows
  the diff, and the user decides whether to merge.
- **Sandbox:** the coding agent runs inside `srt`, through `srt-runner`. Write access only to
  the copy and the agent's own config folder. Network only to that agent's model API host;
  any other host is a live network question for that run.
- **Agent permissions:** the agent's non-interactive mode with its permission checks on, and a
  fixed allowance set by AgentOS from the user's one approval; anything beyond it is refused
  automatically, never answered yes. Never pass bypass flags (see the spike list below).
- **Credentials:** the coding agent uses its own login, in a config folder used only for
  delegated runs (`~/.config/agentos/coding/<agent>`), which the user logs into once with the
  agent's own login command. AgentOS never reads, copies or logs what is in it, and never
  passes its own secrets. Scrubbed env, same as the shell tool.
- **Limits:** timeout, max turns and cancel (kills the process group). Ctrl-C or a
  cancel from the phone stops it.
- **Results:** summary and diff to the user; full transcript to the audit log. Agent
  output is untrusted data.
- Coding agents count as external tools: risky by default (see `docs/DECISIONS.md`).
- **Step 7 plan:** DELEG 1-17 in `docs/PLAN.md`, approved 2026-12-23.

#### Spike results (item 49, 2026-12-25, no login, no model call)
Run on macOS with srt 0.0.84, inside a delegation-like sandbox (home unreadable, writes only to a
throwaway copy, a config folder and a scratch folder, network only to `api.anthropic.com` or
none). Only `--version`, `--help`, `auth --help` and `auth status` (empty config folder, no
network) were run.
- **Codex is not installed** on the owner's Mac (`codex` not on PATH). Its adapter is built from
  its documentation only and is unverified until it is installed; its fixtures are marked so.
- **Claude Code 2.1.352** starts inside srt: `--version` and `--help` work and contact no host.
- **Nested sandbox:** a Seatbelt profile cannot be applied inside srt (`sandbox-exec:
  sandbox_apply: Operation not permitted`). So the agent's own sandbox cannot run nested. As
  the approved question 1 says, srt stays the outer wall and only the agent's own layer is off:
  Claude Code's command sandbox is off unless its settings turn it on, and AgentOS never turns it
  on; Codex runs with `--sandbox danger-full-access` inside srt.
- **Config folder:** `CLAUDE_CONFIG_DIR` moves Claude Code's whole config folder (it wrote
  `.claude.json` and `backups/` there and nothing in the sandbox home). `claude auth status`
  prints JSON (`"loggedIn": false`) and exits 1 when that folder has no login. Codex uses
  `CODEX_HOME` (documented default `~/.codex`, holding `auth.json` or the keyring).
- **Login from the sandbox:** not yet known. Claude Code keeps a subscription login in the macOS
  keychain; whether srt lets it read that entry needs the owner to log in once into the
  separate folder (`CLAUDE_CONFIG_DIR=~/.config/agentos/coding/claude claude auth login`), then
  `claude auth status` inside srt answers it with no model call. `--bare` is not usable: it
  never reads the keychain.
- **Limits:** `--max-budget-usd <amount>` exists (print mode). `--max-turns` is not in `--help`
  but is in Claude Code's CLI reference for print mode; AgentOS passes it and also counts turns
  from the events (DELEG 13). Codex documents no turn or money limit: turns and time only.
- **Permission flags:** `--permission-prompts none` makes anything that would prompt a refusal,
  which is question 4 (a). The fixed allowance is `--permission-mode dontAsk` with
  `--allowedTools` naming the edit, read, search and Bash tools; `--setting-sources user` and
  `--strict-mcp-config` keep the repository's own settings and MCP servers from widening it;
  `--no-session-persistence` keeps transcripts out of the config folder.
- **Never on a command line (DELEG 8):** `--dangerously-skip-permissions`,
  `--allow-dangerously-skip-permissions`, `--permission-mode bypassPermissions`,
  `--permission-mode auto` (the agent's own classifier would approve its own actions,
  invariant 8), `--dangerously-bypass-approvals-and-sandbox`, `--yolo`, `--full-auto`,
  `--approve-for-me`.
- **Hosts:** Claude Code needs `api.anthropic.com`. Codex needs `api.openai.com` with an API key
  login, and `chatgpt.com` with a ChatGPT login (from its docs, unverified). Telemetry off:
  `DISABLE_TELEMETRY=1` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`; Codex has no documented
  variable, only config keys (`analytics.enabled = false`, `check_for_update_on_startup = false`),
  passed as `-c` overrides.
- **srt config:** `network.deniedDomains` is required next to `allowedDomains`.
- **Fixtures:** `tests/fixtures/coding_agents/` holds event streams written from each agent's
  documentation; they are re-recorded from a real run only in item 96.
