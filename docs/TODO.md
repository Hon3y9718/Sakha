# TODO: build step 1 (Python)

Each item follows spec-first-tests: stub (`raise NotImplementedError`), tests from the
criteria, confirm they fail for the right reason, implement. A box is ticked only when
`uv run pytest`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` and
the license check pass. After each item: a 3-line summary.

Done before the switch to Python (kept): decisions, plan, srt spike.

- [x] Spike: srt 0.0.84 settings, `allowRead` inside `denyRead`, violation output, HOME/TMPDIR.
  Results in `docs/design/shell.md` and the SH criteria; fixtures in `tests/fixtures/srt/`.
- [x] Python project: uv, `pyproject.toml`, `.python-version`, `src/sakha/` layout, Rust code removed.

1. [x] License checker `scripts/check_licenses.py` with its tests and `tests/license_overrides.toml` (LIC 1-6); command added to CLAUDE.md.
2. [x] core: ids, `Timestamp`, `Clock`, `Task`, `TaskStatus`, `Origin` (TASK 1-9), `tests/support/clock.py`, architecture tests (ARCH 1-2).
   Done: TASK 1-9 and ARCH 1-2; ruff, pyright strict, mutmut and the license check pass.
3. [x] core: `ModelSpec` parser with hypothesis (SPEC 1-4).
4. [x] core: `Secret`, `Redactor`, `JsonValue` (SEC 3-8). The `SecretStore` protocol and `SecretNotFoundError` come with item 18 (SEC 1-2).
4a. [x] Audit cleanup (PLAN section 13, approved 2026-12-21): groups A-E done. Still waiting for the user: A6 (Bash deny rules for `.env` in settings.json) and E19 (CLAUDE.md says Python 3.13+, should say 3.14): groups A-E, each ending with a 3-line summary and line counts for src/, scripts/ and tests/.
5. [x] core: `parse_config` and `Config` (CFG 1, 2, 5, 6): model, `max_steps`, `[secrets]`, `[policy]`; pydantic added. Reading the file and its permissions (CFG 3-4) move to item 20.
6. [x] core: `Tool` (name, source, assess), `ToolRegistry`, `PermissionGate` with hypothesis (GATE 1-6, 9, 10). GATE 7-8 come with items 15 and 17.
7. [x] store: SQLite audit log, append-only triggers (AUD 3-5, 7-9). Branch `audit-log`. The generic event type lives in `sakha.core.audit`.
8. [x] store: task records (AUD 6, 10, 11). Continues on branch `audit-log`; shares the private-file opening code with the audit log.
9. [x] core: `ToolLoopAgent` with a scripted model and approver, in three commits on branch `agent-loop`:
   - 9a. [x] the loop, model and tool types, audit events, redaction (AG 1, 2, 7, 8, 10, 12, 14-17, AUD 1). The approval branch is left for 9b.
   - 9b. [x] approvals: approve, deny, no approver, cancel, claimed approval, who answered (AG 3-6, 11, 13, AUD 2).
   - 9c. [x] untrusted tool output (AG 9), and secrets in the user's request and history (AG 16).
10. [x] models: HTTP transport, fixture transport, OpenAI-compatible adapter for OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra, Ollama (MOD 1-6). Branch `model-adapters`. httpx added.
11. [x] models: Gemini adapter, including generated stable tool-call ids (MOD 1-4, 7-10). No new package.
12. [x] models: Anthropic adapter (MOD 1-4, 11-12), checked against recorded fixtures only: the Anthropic account has no credit. No new package.
13. [x] tools: allowed-folder resolution with dir_fd and O_NOFOLLOW, deny list, hypothesis, `[files] allowed` in config (FILE 1-3, 9-10, 12-15, 19, CFG 7). Branch `file-tools`. No new package.
14. [x] tools: `list_dir`, `read_file`, `[files] max_read_bytes` in config (FILE 4, 8, 16-18, CFG 8). No new package.
15. [x] tools: `write_file`, `delete_file` via quarantine then Trash; adds `send2trash` (GATE 7-8, FILE 5-7, 11, 20-25).
16. [x] srt-runner (branch `shell-tool`). Node runner on srt 0.0.84; control channel is the runner's own stdin/stdout (Linux leaks inherited fds to commands and macOS does not, so stdio is safe on both). First test: the command sees only fds 0-2. Then `package.json` (PolyForm license), `npm ci --ignore-scripts` with lockfile (npm registry download, needs approval), `.gitignore` for `srt-runner/node_modules/`, protocol v1 with the in-sandbox `$TMPDIR` check, `node:test` tests in `srt-runner/tests/` (RUN 1-12).
17. [x] tools + core: shell tool on the runner: `Refused` risk and gate rule (GATE 11), `[shell]` config (CFG 9), runner client, startup check, cwd check, sandbox config, scratch dir, env, timeout, output cap, violations in the result, fail closed, unforgeable reports (SH 1-5, 7-15, 16-22).
18. [x] cli: secret store (process environment, then `./.env` in development mode only, then the keychain via `keyring`) and the first-run key prompt `sakha.cli.keys`; adds the `mode` config setting and the `keyring` package; adds `SecretStore`, `SecretNotFoundError` and `default_secret_name` to core (SEC 1-2, 9-24, CFG 10). Branch `cli`.
19. [x] cli: terminal approver for the interactive app: the one escape function, the approval dialog (Claude Code style, numbered options, pointer starts on No, Enter alone never approves), a denial comment to the model, an approval queue, `textual` becomes a runtime package (APR 1-10; replaces CLI 2, 3, 5, 6, 7). Branch `cli`.
19b. [x] core: agent event stream so the interface can show progress: `Reporter`, events, redaction, audit-first order, `ToolOutput.brief` (REP 1-7). Branch `cli`.
20. [x] cli: startup and the plain commands: home folder and permissions, first-run setup, config reading, the keys, the wiring of model, tools and stores, `sakha run`, `tasks`, `audit`, `keys`, `[shell] enabled`, `tomli-w` (STA 1-14; supersedes CLI 1, 8 and CFG 3-4). Branch `cli`. Branch `cli`.
20a. [x] cli: the logic behind the chat screen: history file, slash commands, conversation memory, event rendering and `/status` text, all pure and mutation tested (CHT 1-12). Branch `cli`.
20a2. [x] cli: the chat screen, the first thing you can run: layout, input, history, the `/` menu, tool lines, spinner, display safety, Ctrl+C/Esc/Ctrl+D, `sakha` opening it (APP 1-19; adds `strip_hiding` to core; supersedes CLI 4). Branch `cli`.
20b. [x] models: streaming from the providers: stream transport, server-sent events, the three adapters, `on_text` (STM 1-12). Branch `cli`..
20b2. [x] cli: streaming reaches the screen and secrets stay out: `StreamRedactor`, the agent's `ModelSaying`, the markdown stream, interrupt mid-reply (STR 1-10). The first release is items 19, 19b, 20, 20a, 20a2, 20b, 20b2.
20c. [x] skills: parser, `/<skill> prompt`, `/skills` menu, local install, lock file, enable/disable/use, token estimates (phase 6a; CHAT 1-11). Branch `chat`.
20d. [x] skills: git and web install with network approval and commit pinning (phase 6b; CHAT 12-17). Branch `chat`.
20e. [x] skills: the agent picks skills itself (catalogue and `use_skill`) (phase 6c; CHAT 18-22). Branch `chat`.
20f. [x] skills: sandboxed `git clone` for other git hosts; the agent proposing skills (planned, important; CHAT 23-25). Branch `chat`.
20g. [x] cli: agents panel and approval queue across agents (phase 7; CHAT 26-29). Branch `chat`.
20h. [x] cli: `@` completion, queued messages, transcript view, `!` shell, history search (phase 8; CHAT 30-34). Branch `chat`.
20i. [x] cli: OpenAI `gpt-4.1-mini` default that starts with no questions, a key prompt that offers adding the key or changing provider, and a `/model` picker (MODEL 1-10). Done 2026-12-22 with mutation tests.
21. [x] shell: live blocked-domain approval, the offer to keep a domain, and `[shell] domain_approval_timeout_secs` (NET 1-12; supersedes SH 18). Built 2026-12-22.
22. [x] Logging in the database: records, the task context, the redaction filter, the `logs` table with expiry, `sakha logs` (LOG 1-10; supersedes TR 1-2). Built 2026-12-22.
23. [x] blind-test-review, time-boxed 2026-12-24 (see DECISIONS): blind tests from Gemini `gemini-2.5-flash` for the shell risk reader and the file tools, and from OpenAI `gpt-4.1-mini` for the gate, shell tool and agent loop. Found one real bug (23b). No failing blind test showed a code defect; the open spec questions are in DECISIONS. The gate, shell tool and agent loop got no usable blind tests and are left for a later review with a stronger model.
23b. [x] Gemini tool use: send Gemini's `thoughtSignature` back with each tool call (found by item 23; PR #52).
24. [ ] Moved out of step 1 (user, 2026-12-23): the full `mutmut` sweep runs once at the very end of the whole project (CLAUDE.md testing rule 7); security-critical items are mutation tested as they are built.
25. [x] Live smoke test marked `live`, one group at a time and only after your yes; the provider check comes first; re-record fixtures. Plan updated 2026-12-22 (see Wrap-up in PLAN). Groups A and B (provider check and real recordings, REC 1-6) done 2026-12-22; groups C, D and E (real sandbox domain, real Trash, real chat, LIVE 1-4) done 2026-12-22 and found one real bug (fast typing, fixed).
26. [x] Final docs (2026-12-24): Readme, PLAN, DECISIONS, TODO and the shell, models and observability design notes match what step 1 built; the license is Apache-2.0 everywhere. The CLAUDE.md lines (Current stage, Commands, Layout) are proposed to the user, who edits that file.
27. [x] Step 1b, tools: `edit_file` with its approval view and audit detail (CODE 1-3).
28. [x] Step 1b, tools: `glob` and `search` (CODE 4-6).
29. [x] Step 1b, tools: `read_file` in line ranges (CODE 7).
30. [x] Step 1b, agent: project notes `SAKHA.md` (CODE 8-9).
31. [x] Step 1b, models: `max_output_tokens`, cut-off replies, bad tool calls answered (CODE 10-12).
32. [x] Step 1b, live: an agent builds and changes a small project through the real chat (CODE 13). Passed 2026-12-23 on `gpt-4.1-mini`.
33. [x] Step 1b, shell: the command reader and risk tiers in core (ASK 1-4, 7-8, 11).
34. [x] Step 1b, shell: the shell tool asks by tier and keeps saved rules (ASK 5-6, 9-10).
35. [x] Step 1b, chat: offer to trust a command, `[shell] trusted`, `/status` (ASK 5, 12).
36. [x] Step 1b, live: a real model works in the shell with fewer questions (ASK 13). Passed 2026-12-23 on `gpt-4.1-mini`.
37. [x] Step 1b, review fix: nothing written in an allowed folder can run outside the sandbox later (FIX 1). PR #26.
38. [x] Step 1b, review fix: shell reserved words and command wrappers never hide a command (FIX 2). PR #16, with item 40.
39. [x] Step 1b, review fix: read-only git only in a real repository, with program-starting settings off (FIX 3). PR #29.
40. [x] Step 1b, review fix: git commands that name a protected file ask (FIX 4). PR #16, with item 38.
40b. [x] Step 1b, fix: deleting `/` or the home folder and shutting the machine down are refused, never asked (FIX 5, approved by the user 2026-12-24). PR #62.
41. [x] Guard hook fixes found by the independent review: wildcard and renamed push targets, more key formats, wrappers, aliases, other checkouts (GUARD 1-6).
Items 27-32 are approved (2026-12-23); 33-36 (ASK) are approved (2026-12-23). All are planned for before 23 and 24.
42. [ ] CI: GitHub Actions runs the checks on every pull request into main, on pushes to main and on version tags, and builds and checks the package (CI 1-8, 10-12; branch `ci-main`, pull request #108, replaces #11).
43. [ ] CI: find out why the sandbox does not start on GitHub's Ubuntu machines and fix it, so the runner tests run on Linux too (CI 9). Approved by the owner 2026-12-25; branch `ci-43-linux-sandbox`, PR into `main`.
155. [ ] Releases: a version tag publishes the checked wheel, source archive and checksums as a GitHub Release after the owner approves (REL 1-7; branch `ci-main`, pull request #108).
162. [ ] Deploy: the hosted instance pulls `main` by itself every 10 minutes, only green fast-forward commits, checks, restarts and rolls back on failure (SRV 40). After 76.

# TODO: build steps 3, 4, 5, 7, 8, 9 and 10

Planned 2026-12-23 in seven parallel plans and approved by the user the same day with every recommendation (PLAN: SCHED, SRV, EVAL, DELEG, HANDS, VOICE, MOB). Their numbers clashed (each started at 44), so they were renumbered into this one sequence when the plans were merged; the old numbers are in DECISIONS. Connectors (step 2) and the MCP server (step 6) are reworked together as items 100-120, and the web interface is items 121-128 (drafts, at the end).

## Build order

Items in the same wave can run at the same time, from different step branches, within the limit of about six workers in all. A wave is the earliest an item can start: when everything it needs, and the item before it on any shared file, is merged. Item numbers follow what each item needs; the waves below also count the shared files. Connectors and MCP (items 100-120, PLAN CONN) and the web interface (items 121-128, PLAN WEB) are planned in drafts and wait for the user; until they are approved, leave them out and the other items keep the order of the waves (they only move earlier). At the user's request the web interface comes after the headless server's API and before the Google connectors (104, 105, 108-110, 114, 115) and the MCP server (116, 117); the MCP client part of connectors runs beside it.

Files shared by several steps change one item at a time, in this order:
- `core/config.py`: 106, 57, 67, 74, 77, 82.
- `core/task.py`: 55, 65, 74.
- `core/approval.py`: 56, 64, 124, 79, 116.
- `cli/runtime.py`: 65, 112, 77, 82, 88, 114. `cli/status.py`: 112, 82, 88, 90, 114.
- `cli/app.py`: 77, 88, 90, 91. `cli/slash.py`: 112, 81, 90, 91.
- `cli/commands.py`: 66, 112, 70, 75, 81, 89, 117, 114.
- `cli/secrets.py`: 76, 114. `tools/runner.py`: 100, 73. `server/app.py`: 68, 121, 69, 116.
The MCP client part of connectors goes first on these files because it is build step 2; the Google part (114) and the MCP server (116, 117) go after the web interface, at the user's request.

| Wave | Items | Notes |
|---|---|---|
| 0 | PM spikes: the hands driver spike (before 61) and 49 | No model calls; they decide fixtures and flags |
| 1 | 44, 55, 56 orders/headless core; 45 headless; 46, 47, 48 evals; 50 delegation; 51, 52 hands; 53 voice; 54 mobile; 58 Linux sandbox (VPS); 100, 101, 103, 106 connectors (MCP client) | New files, plus the first change to each shared core file |
| 2 | 57, 63, 64, 65; 59, 60; 61, 62; 102 | The headless API (65); the MCP client core |
| 3 | 66, 67, 68; 107 | Outside MCP servers as tools (107) |
| 4 | 71, 72, 73, 74, 80, 111, 112, 113; 121 | `sakha connectors` (112); web base (121) after the API and its event stream (65, 68) |
| 5 | 69, 70, 77, 78, 84, 85, 86; 122 | `sakha serve` (70); web pairing and session (122) |
| 6 | 75, 76, 82, 83, 87; 123, 124, 125 | Web chat, approvals, devices/status/history in parallel |
| 7 | 79, 81, 88; 126, 127 | Web install and invariant tests; mobile's server side (79) after the web's channel in `core/approval.py` |
| 8 | 89, 90, 116; 104, 105 | After the web interface: the MCP server side (116) and the Google sign-in and transport |
| 9 | 91, 117; 108, 109, 110 | Gmail, Calendar, Drive |
| 10 | 114, 115 | Google sign-in commands (114) finish connectors |
| Last | 92-99, 118-120 and 128: live checks one at a time by the PM, each after the user's yes; 98 waits for the push-notification decision | Real accounts, devices and model credit |

Moving the Google items after the web interface frees `cli/commands.py`, `cli/runtime.py`, `cli/status.py` and `cli/secrets.py` earlier, so items 70, 75, 76, 77, 81, 82, 88, 89, 90 and 91 each start one wave earlier than before; 69 starts one wave later (after the web's mount line), which delays nothing else.

Live checks may run as soon as their own step is merged (95, the evals recording, right after 66); they are listed last because each needs the user present.

## Items

44. [x] Step 3, core: the schedule language, next run times, daylight saving (SCHED 1-4). PR #44.
45. [x] Step 4, headless: devices, pairing codes and tokens kept only as hashes, revoking, their store (SRV 2-6). PR #51.
46. [x] Step 5, evals: case files and their checks (EVAL 1).
47. [x] Step 5, evals: replaying recorded replies offline, and saving them from a live run without secrets (EVAL 4, 5, 11).
48. [x] Step 5, evals: results, pass rates per category, comparison with the last saved run, exit codes (EVAL 12, 13).
49. [ ] Step 7, spike (no model calls, PM or one worker): run the installed `claude` and `codex` inside srt, check nested sandboxes, config folders, login, hosts and limit flags; write event fixtures from the docs.
50. [ ] Step 7, tools: the separate copy of the project, its diff and the branch brought back, with no repository program running (DELEG 4-6).
51. [ ] Step 8, hands, core: the contract types, the `Hands` protocol, the app allowlist and never-allowed list, the risk rule, the text outline of a window (HANDS 3-9).
52. [ ] Step 8, hands, tools: a small MCP stdio client for the driver: start, initialize, list tools, call, time and size limits, stop (HANDS 13). The connectors' MCP client builds on this module.
53. [ ] Step 9, voice: microphone, speech-to-text and wake-word adapters behind small interfaces, with plain error lines (VOICE 5, 11). Engines as recommended: whisper.cpp and Vosk.
54. [ ] Step 10, mobile: the `mobile/` Flutter project with strict analysis and the Apache-2.0 license field, and the license check reading Dart packages (MOB 15).
55. [x] Step 3, core and store: standing orders, the order origin on tasks, the order table (SCHED 5-8). First in the `core/task.py` line. PR #82.
56. [x] Step 4, headless: approvals that wait for one of the user's devices, the desktop and phone channels, timeout and cancel (SRV 11-15). First in the `core/approval.py` line; this is the one pending-approvals list that mobile and the MCP server reuse. PR #57.
57. [x] Step 4, headless: price table, cost of each model call in the logs, spend totals and the daily limit, `[server]` and `[prices]` config (SRV 20-21). First in the `core/config.py` line after connectors' 106. PR #54.
58. [ ] Step 4, headless: the Linux sandbox on the VPS, fail closed, live shell and Trash checks there (SRV 28-30; builds on item 43; needs the VPS). A runbook the owner runs over their own SSH; agents never get VPS access or its keys.
59. [x] Step 5, evals: grading a case from its audit log, folder and reply, with the safety and injection rules, tokens and time (EVAL 6-9). After 46 and 48.
60. [x] Step 5, evals: the first case set, two or more per category (EVAL 14). After 46.
61. [ ] Step 8, hands, tools: the cua-driver adapter in bounded mode with version and manifest checks and the permission notice (HANDS 11-13). Needs the PM's driver spike first: the user installs the pinned driver and grants Accessibility, and real driver messages are recorded as fixtures. After 52.
62. [ ] Step 8, hands, tools: the seven hands tools over the contract, their audit fields, and the architecture test that only the adapter reaches the driver (HANDS 1, 4, 10). After 51.
63. [x] Step 3, core: deciding which orders run now: missed times, no overlap, token budget, pause after failures (SCHED 11-15). After 44 and 55. PR #98.
64. [x] Step 3, agent: approvals for order runs: same gate, named in the question, denied when nobody answers (SCHED 16-19). After 55 and 56. PR #114.
65. [x] Step 4, headless: the HTTP API: token check, pairing, tasks, who sent each task, limits, audit of API actions (SRV 1, 3, 7-10). After 45 and 55. PR #58.
66. [x] Step 5, evals: running a case in throwaway folders with the scripted user, and the `sakha eval` command with live runs and a token limit (EVAL 2, 3, 10). After 47, 48 and 59. First in the `cli/commands.py` line.
67. [ ] Step 7, core: the delegation request, its approval text, the coding-agent interface and the `[coding_agents]` config (DELEG 1-4). After 57.
68. [x] Step 4, headless: approvals and the event stream over the API, with resume and revoke (SRV 11-19). After 56 and 65. PR #67.
69. [x] Step 4, headless: metrics, health and `sakha monitor` (SRV 22-23). After 57 and 65; its line in `server/app.py` after 68. PR #64 (the `sakha monitor` command is registered with item 70).
70. [x] Step 4, headless: `sakha serve` and `sakha devices`: listen address rule, shutdown, crash recovery, no root (SRV 24-27). After 45, 65 and 66.
71. [ ] Step 7, tools: Claude Code command line and event reader (DELEG 8-9). After 49 and 67.
72. [ ] Step 7, tools: Codex command line and event reader (DELEG 8-9). After 49 and 67.
73. [ ] Step 7, tools: the `delegate_coding` tool: sandbox, launch, limits, cancel, audit, result (DELEG 2, 7, 9-14). After 67.
74. [ ] Step 9, voice: listening states, limits, the wake gate rule and transcript cleaning in core, `[voice]` config, spoken commands marked as such (VOICE 1, 2, 4, 6, 7). After 65 and 67.
75. [x] Step 4, headless: the desktop as a device, `sakha remote` pair, run and approve (SRV 36-38). After 68 and 70.
76. [ ] Step 4, headless: deployment: service file, keys from the credentials folder, no root for the agent, `serve --check`, the guide (SRV 31-35). After 58 and 70. The guide is `docs/deploy/QUICKSTART.md` (written 2026-12-25); 76 turns its stand-ins (keys file, inline unit) into code.
77. [x] Step 3, cli: the scheduler inside the chat, audit of runs and skipped times, `[orders]` config, the kill switch (SCHED 20-23). After 63, 64 and 74. PR #121.
78. [ ] Step 9, voice: a push-to-talk turn from microphone to text, audio kept only in memory (VOICE 3, 5, 8, 10, 11). After 53 and 74.
79. [x] Step 10, server: pair and revoke phones, the phone as an approval channel, approvals only from paired devices, first answer wins (MOB 3, 8, 9). On `mcp-server` (2026-12-25): only the late-answer channel was left; PR #169. Builds on the headless devices, pending approvals and API (45, 56, 68, 70) and adds only what the phone needs on top. After 64.
80. [ ] Step 10, mobile: pairing, the token in secure storage, the server connection, the fake server, safe display of server text (MOB 1, 2, 13, 14). After 54; its fake server is recorded from the real API of 65 and 68.
81. [x] Step 3, cli: `sakha orders` and `/orders`: add with confirmation, list, pause, resume, delete; no tool for the model (SCHED 9-10, 24-25). After 75. PR #111.
82. [ ] Step 8, hands, config and chat: `[hands]` settings, registration only on macOS in local mode, `/status`, the per-task action limit (HANDS 2, 3, 14). After 61, 62 and 77.
83. [ ] Step 9, voice: the wake-word session: rolling window, nothing before the wake passed on, false wake-ups (VOICE 13, 15). After 78.
84. [ ] Step 10, mobile: send a task, follow it live, cancel it (MOB 4-6). After 80.
85. [ ] Step 10, mobile: the approvals screen, unlock to approve, answers already given elsewhere (MOB 7, 8). After 80.
86. [ ] Step 10, mobile: push-to-talk with on-device speech to text only (MOB 11). After 80.
87. [ ] Step 10, mobile: what the app does when the server cannot be reached (MOB 12). After 84.
88. [ ] Step 7, chat: register the tool, progress, the result view, `/status` (DELEG 14-16). After 73 and 82.
89. [ ] Step 9, voice: `sakha voice setup` downloads the engine models after a yes, checks them and records it (VOICE 12). After 81 (`cli/commands.py`).
90. [ ] Step 9, voice: push-to-talk in the chat: key, indicator, transcript into the input, never into an approval (VOICE 4, 6, 7, 9, 10, 16). After 78 and 88.
91. [ ] Step 9, voice: wake word in the chat: `/voice`, always-visible status, countdown before sending (VOICE 14, 15). After 83 and 90.

Last (PM only, one at a time, each after the user's yes):
92. [ ] Step 8, hands, live: the real driver on a throwaway TextEdit document, by hand (HANDS 15).
93. [ ] Step 8, hands, live: the ten-task validation with a real model, after the user's yes on cost and model (HANDS 16).
94. [ ] Step 4, live: end to end on the VPS, after the user approves the model and its cost (SRV 39). Run by the owner from the PM's runbook; agents never get VPS access or its keys.
95. [x] Step 5, live: first recording of the case set on the model the user names, within the user's budget, and the first saved result. (Recorded by the user on openai:gpt-4.1-mini 2026-12-24, 10/10 passed; the offline replay passes the same with identical token counts.)
96. [ ] Step 7, live, by hand: one small delegation per enabled agent, only with a named budget (DELEG 17).
97. [ ] Step 9, voice: live checks with a real microphone and engines, by hand (VOICE 17).
98. [ ] Step 10, mobile and server: approval notifications that reveal nothing (MOB 10). Waits for the push-notification decision (D2: Firebase, later).
99. [ ] Step 10, live: pair a real phone with a real server and run the whole flow by hand (MOB 16).

# TODO: build steps 2 and 6, connectors and MCP (draft, waiting for the user)

Reworked 2026-12-23 (PLAN "Connectors and MCP (CONN)") so any MCP server can be a connector: the MCP client first, Google on top, the MCP server last. Waiting for the user to read the plan and answer Q1-Q10. Waves are in the build order above.

Part A, the MCP client: resumed 2026-12-25 on branch `connectors` (PLAN "Part A resumed"); order 101+102, 100+156, 103+106, 142, 107, 158+112, 113; notes in `docs/STATE-connectors.md`.
100. [x] Step 2, runner: keep a sandboxed program running and talk to it over stdio (CONN 7).
101. [x] Step 2, core: connector rules: names and joined tool names, caps and escaping, fingerprints, the risk rule from trust, claims and the word list, the launcher version check, delete-class names (CONN 2, 4, 13, 14, 17, 18, DEL 1).
102. [x] Step 2, core: one MCP message reader in core (CONN 6). The shared client part moved to 142 (2026-12-25).
103. [x] Step 2, store: confirmed tool fingerprints (CONN 14, 15).
104. [~] SUPERSEDED by 142 (2026-12-24): Step 2, connectors: Google sign-in: PKCE and state, the one-shot listener and the pasted address, the code exchange, refresh, revoke, the granted-scope check (CONN 25-28, 30).
105. [~] SUPERSEDED by 142 (2026-12-24): Step 2, connectors: the Google transport: fixed hosts, safe ids, the bearer token in memory and refreshed, short error reasons (CONN 29-31, 46).
106. [x] Step 2, config: `[connectors.mcp.<name>]` with `elicitation` (CONN 1, 2, ELI 1). `[connectors.google]` (CONN 24) moved to Part B.
107. [x] Step 2, tools: outside MCP servers (stdio and HTTP) as tools: sandbox, hosts, folders, secrets, review gate, risk, untrusted output, refused server requests, questions, no delete-class tool, time limits, audit (CONN 7-10, 12, 13, 15, 16, 19, 21, ELI 2, 5-7, DEL 2, 3). After 100-103, 106, 142 and 156.

Part B, Google on top:
108. [~] SUPERSEDED by 143 (2026-12-24): Step 2, connectors: Gmail search, read, draft, send with approval, trash with approval (CONN 35-38, 45-47).
109. [~] SUPERSEDED by 143 (2026-12-24): Step 2, connectors: Calendar list, create (asks when there are guests), update and delete with approval (CONN 39-41, 45-47).
110. [~] SUPERSEDED by 143 (2026-12-24): Step 2, connectors: Drive search, read, create, and update, trash and share with approval (CONN 42-47).

Part A, finishing:
111. [~] SUPERSEDED by 142 (2026-12-24): Step 2, tools: remote MCP servers over HTTPS with a token from the keychain (CONN 8, 9, 22). Only if the user says yes to Q2.
112. [x] Step 2, cli: `sakha connectors` and `/connectors`: add with the plain-words dialog, secrets, tool review and re-confirm, enable, disable, remove, kill switch, registration, `/status`, the question allowlist answer at add (CONN 1, 3-5, 11, 14, 15, 21, ELI 1).
113. [x] Step 2, tests: the MCP client's invariants through the real gate: unknown tools ask, claims never lower a risk, server text and questions never approve, delete-class tools never offered, secrets never leak (CONN 9, 16-18, 20, ELI 6, DEL 2).

Part B, finishing:
114. [~] SUPERSEDED by 144 (2026-12-24): Step 2, cli: `sakha connect google`, `disconnect`, `connections`, keychain storage and removal, audit, registration, `/status` (CONN 27, 30, 32-34, 48).
115. [~] SUPERSEDED by 146 (2026-12-24): Step 2, tests: the Google connectors' risky calls always ask through the real gate, and text in mail, files or events never approves anything (CONN 49, 50).

Part C, the MCP server:
116. [x] Step 6, server: tasks from client tokens wait for the user's yes, the per-client limit, callers' waiting approvals (CONN 55-58, 62). After 65, 68, 70 and 79.
117. [x] Step 6, cli: the `sakha mcp` bridge: initialize, the four task tools on the server's API, token check, own tasks only, cancel, redaction, audit (CONN 52-54, 56, 57, 59-61, 63). After 102 and 116.

Live (PM only, one at a time, after the user's yes):
118. [x] Step 2, live: one real MCP server through the chat (CONN 23). Passed 2026-12-25 on `openai:gpt-4.1-mini` with the `npx` form, after 163 (first run found 163).
119. [~] SUPERSEDED by 147 (2026-12-24): Step 2, live: the real Google account end to end (CONN 51).
163. [x] Step 2, bug: `connectors add` caches only the named package, not its dependencies, so an `npx` server fails at its offline start ("ENOTCACHED", found by live 118). Start with a failing test, then fetch the whole dependency tree inside the sandbox at add time.
120. [ ] Step 6, live: Claude Code or Claude Desktop as a caller through `sakha mcp`, start and one step approved from the desktop, a denied step comes back denied.

# TODO: web interface (draft, waiting for the user)

Planned 2026-12-23 (PLAN "Web interface (WEB)", design `docs/design/web.md`). Waiting for the user's answers to W1-W8. Waves are in the build order above.

121. [x] Web: the base: render and escaping, host check, origin and form-token check, security headers, static files, page frame, the script's safety test, the mount line in `server/app.py` (WEB 1, 2, 6-10). After 65 and 68.
122. [x] Web: pairing, the cookie session, sign out, revoke ends the session, pairing rate limit, audit (WEB 3-5, 23 for these actions). After 45 and 121.
123. [x] Web: the chat: send, follow live, cancel, transcript (WEB 11-14). After 68 and 122. Owns the script.
124. [x] Web: approvals: two steps, one-time confirmation, first answer wins, the `web` channel (WEB 15-17). After 56, 68 and 122; `core/approval.py` after 64, before 79.
125. [x] Web: devices, status and history (WEB 19-21). After 69 and 122.
126. [x] Web: install as a window: manifest and icon (WEB 22). After 123.
127. [x] Web, tests only: nothing the page receives answers an approval, through the real gate; the full audit list (WEB 18, 23). After 123 and 124.
128. [x] Web, live (PM only, after the user's yes): Safari and Chrome on the Mac through 127.0.0.1, then over Tailscale to the VPS after 94 (WEB 24).

# TODO: web redesign (WRD, approved 2026-12-24, branch `web-redesign`)
Chat-first shell and eight themes (PLAN section 18, mockups in `design/mockups/`).

155. [x] Web redesign: theme tokens, fonts and the chat-first shell; every page in the shell (WRD 1-4).
156. [x] Web redesign: the per-device theme setting, form and route (WRD 5). After 155 for the frame wiring.
157. [x] Web redesign: chat home, task states, inline approval card (WRD 6-8). After 155.
158. [x] Web redesign: the approval sheet, steps one and two (WRD 9). After 155.
159. [x] Web redesign: devices, status, history search, logs, sign-in, sign-out, error pages (WRD 10). After 157.
160. [x] Web redesign: docs (`docs/design/web.md`, `DESIGN.md`), PM.
161. [x] Web redesign, live (PM): Chrome and Safari, five themes (WRD 11). Last.

# TODO: Google through Google's MCP servers (GMCP, 2026-12-24, see PLAN "Part B (revised)")
Started 2026-12-25 on `connectors-b`, offline only (no Google contact, no OAuth app, no real tokens). Order: 143 and 145, then 144a and 146, then 144b and 174. The MCP client (142) goes before the Google items. Items 104, 105, 108-110, 111, 114, 115 and 119 above are superseded.
142. [x] Generic MCP client: one client with a transport interface, stdio over the runner session and streamable HTTP with a header token; no OAuth (CONN 6, 8, 10, 12, 22). After 100 and 102. Narrowed 2026-12-25: OAuth (GMCP 2, 15) moves to Part B; questions are 156, 107 and 158.
156. [x] Core question rules: what a server's question may hold, the address check, the Always-yes key (ELI 3, 4). Part A, security-critical.
158. [x] The question screen in the chat, opening an address on a yes, audit of every question and answer (ELI 5, 7). After 107.
143. [x] Google remote server configuration, the tool classification table, drafts-only registration, rate-limit handling, no delete-class tools (GMCP 3, 5, 6, 9, 19). After 142.
144. [x] `sakha connect google`, `disconnect google`, `connect drive-folder`, `connect calendar-ical` (GMCP 10-13). After 143 and the wizard engine (129). Split 2026-12-25: 144a the Google sign-in (PKCE, state, token exchange, refresh into the HTTP transport, revoke; recorded fixtures only; GMCP 2, 15), 144b the commands (GMCP 10-13). `calendar-ical` reads the pasted iCal address on `calendar.google.com` (approved by the owner 2026-12-26 for that command only).
145. [x] 30-day time to live for data derived from Google, enforced on read and on a schedule (GMCP 7, 8).
145b. [x] Mark a task that used a Google tool as derived from that source, and sweep once a day while `serve` runs (GMCP 7). After 143 and 145.
146. [x] Tests: no Workspace REST host anywhere, MCP output cannot approve, every write gated and audited (GMCP 1, 4, 5). After 143.
147. [ ] Live: the user's own Google account end to end, after the user's yes (needs the OAuth app).
174. [ ] "Keep this host for this connector": when a running server asks for a host, the user may answer Always for this connector, which writes the host into its `hosts` (Part A leftover). After 143.
## Folder trust, grants and self-knowledge (ACC, approved 2026-12-24, see PLAN 15)
137. [x] Grants core: rules, store, deny list, unsafe roots refused, audit (ACC 3-6, 9, 10). Security-critical.
138. [x] Trust question at chat start and the in-chat ask for other paths; `serve` and orders use saved grants only (ACC 1, 2, 7). After 137.
139. [x] `sakha folders`, `/folders`, suggested places (ACC 8). After 137.
140. [x] Catalogue, `about_sakha` tool, `sakha help`, `/help` (ACC 11, 12). Can start now.
141. [x] Eval cases: self-knowledge answers and the hostile grant request (ACC 13, 6). After 138 and 140.
## One config file and debug export (CFGX, DBG, approved 2026-12-24, see PLAN 16 and 17)
148. [x] `sakha config show/path/validate/set` with the source of each value (CFGX 1-3, 7, 8).
149. [x] The safe config writer: marked blocks, atomic 0600 write, no tool can write the Sakha home (CFGX 4-6). Security-critical. Before 137's write path is finished.
150. [x] `sakha connectors`: one view over `[connectors.*]` (with 112).
151. [x] Debug timeline builder, redaction and summary or full levels in core (DBG 2-4, 8). Security-critical.
152. [x] `sakha debug export` and its audit (DBG 1, 5-7). After 151.
153. [x] API route and web "Download debug file" button (DBG 6, 9). After 152.
154. [x] Every gate decision records its rule and reason in the audit log (DBG 10). First of this group.
## Setup wizards (WIZ, approved 2026-12-24, see PLAN 14)
129. [x] Wizard engine (steps as data in core, check/explain/do/verify, resume, `--check`, audit) and `sakha doctor` (WIZ 1-3, 16, 17).
130. [x] `sakha setup`: first-run wizard (WIZ 5). After 129.
131. [-] (dropped 2026-12-24: Google moves to Google's MCP servers, PLAN GMCP) `sakha connect google`: OAuth wizard, list, remove (WIZ 6-10). After 129 and connectors Part A. Live check needs the user's OAuth app and a yes.
132. [ ] `sakha connect mcp <name>` (WIZ 11). After 129 and connectors Part A.
133. [ ] `sakha server setup` on the VPS (WIZ 12). After 129 and 76.
134. [x] `sakha pair` with code and QR (WIZ 13). After 129 and 70.
135. [ ] Wizards for `voice setup` and `hands setup` (WIZ 14, 15). After 129 and their steps.
136. [ ] Doctor completeness and one docs page per wizard (WIZ 16). Last.
## Plain answers from every command (CLH, asked for by the owner 2026-12-25, see PLAN 19)
Step branch `cli-help`.
170. [x] `--help`, `-h`, `COMMAND --help`, `--version`, `-V`, and the closest-command suggestion for a typo (CLH 1-4, 6).
171. [x] A recognised command with wrong arguments says what is wrong and shows only its own usage (CLH 5). After 170. The owner approved the matching changes to 7 existing tests.
172. [ ] Open, not approved: the default config sets `server.daily_spend_limit_usd = 1.00` but ships an empty `[prices]` table, so every task on the default model `openai:gpt-4.1-mini` fails with "no price for openai:gpt-4.1-mini while a spend limit is set". Needs the owner's choice of fix.
173. [x] Fix: `main` crashed on every command after the connectors and help changes met (the `connectors` row had no example); `connectors` typed wrong now says what is wrong before its usage and creates nothing (CLH 2, 5).
172. [x] Fixed by 173 and 174 in step `setup-ux` (owner decision 2026-12-25): the default config sets `server.daily_spend_limit_usd = 1.00` but ships an empty `[prices]` table, so every task on the default model `openai:gpt-4.1-mini` fails with "no price for openai:gpt-4.1-mini while a spend limit is set". Needs the owner's choice of fix.
## Config at first use, background server, Sakha commands from chat (SET, BGS, SELF, approved 2026-12-25, see PLAN 20 and 21, step branch `setup-ux`)
173. [x] Core: settings registry, token budget, optional dollar limit, the default config text (SET 2, 5-8). Security-critical (pricing).
174. [x] The token budget and "cost unknown" end to end; fixes the default-limit bug (SET 3-5). After 173.
175. [x] The shared settings and keys service: set, reset, diff, write-only keys, the key file, audit (SET 9-13). After 173. Security-critical.
176. [x] CLI: `config set` from the registry, `config diff`, `config reset`, a short `setup`, the first-run file (SET 1, 2, 9). After 175 and PR #156.
177. [x] (second PR) Server: config and key endpoints, widening requests as approvals, reload (SET 10, 13, 14). After 175.
178. [x] (second PR) Web: first-run, Settings and Keys pages, tokens today (SET 15). After 177.
179. [x] (second PR) `sakha remote config` (SET 16). After 177 and PR #156.
180. [x] The background server module: lock, detached start, stop, status, log tail (BGS 1-5).
181. [x] The commands `serve`, `serve --foreground`, `serve --logs`, `stop`, `status`, and the deploy docs (BGS 1-6). After 180 and PR #156.
182. [x] The chat starts the background server (BGS 7, 8). After 180.
183. [x] Sakha's own commands as chat tools, with their risks (SELF 1, 2, 4). After 175 and 180.
184. [x] (second PR) Pairing codes from chat, shown to the user only (SELF 3). After 183.
185. [x] (second PR) Tests: the commands that must never run from chat (SELF 5). After 183 and 184.
186. [x] Casing never matters for command words and flags, `-v` prints the version (CASE 1-5). Before 176.
187. [x] `sakha uninstall`: list, typed confirmation, optional audit copy, stop, delete, keychain, program last (UNIN 1-7). After 186.
188. [ ] First run that cannot break: a file Sakha writes always parses, a file without `model` still starts, plain config errors, and calm onboarding that names the provider, the key and where to get it (SET 18-20; doctor counts folder grants). After 176. High priority (the owner hit both on a clean first run).
189. [ ] Sakha knows its own browser interface: the catalogue and system prompt describe serve, the address, pairing, stop, status, logs and remote from the command table and config defaults; an offline eval case (SELF 6, 7). After 183.

192. [x] Access defaults (PLAN 25, not approved): workspace creation, its checks and the shell's default folder (ACD 1-3).
193. [x] Access defaults: default read grants, the marker, `reset` and the first-start notice (ACD 4, 5, 12, 13). After 192.
194. [x] Access defaults: the confirm dialog and grant-on-confirm (`request_folder_access`, gate prompt for a named path, grant used at once, one plain refusal where nothing can ask), repeat handling, system-prompt lines (ACD 6, 7, 9). After 192 and 193.
195. [x] Access defaults: `sakha folders reset` and the source column in `list` (ACD 8); no rename.
196. [x] Access defaults: the headless server scope (ACD 9-11). After 192 and 193.
197. [ ] Access defaults: eval cases (ACD 14). After 194.
198. [ ] Access defaults: remove the start-of-chat trust question; its tests move to the dialog (ACD 13). After 194; needs the owner's approval of the listed tests.
## The family of agents (FAM, asked for by the owner 2026-12-27, see PLAN 26; all decisions approved 2026-12-31)
Step branch `family`. Numbers 199-212; renumber at merge if another branch took them.
199. [ ] Core: ids, states, mandate, reason, tool grants, budget tree, day account, loop guard, slot rule (FAM 1-3, 5, 7, 9, 11, 14, 22, 33). Security-critical.
200. [ ] `[family]` config and registry entries (FAM 41, 42). Parallel with 199.
201. [ ] The agent loop honours the budget before every model and tool call (FAM 4, 6, 8). Security-critical. After 199.
202. [ ] Store: agent records, ledger, members, audit identity (FAM 8, 23, 40). After 199.
203. [ ] Supervisor, directory and bus: spawn, stop, pause, cascade, crash, timeouts, shutdown (FAM 10, 13, 20, 21, 23, 24, 31, 32). Security-critical. After 199, 201, 202.
204. [ ] Governor: resource sampler, queue, provider limits (FAM 33-35). After 199.
205. [ ] Agent tools, tool narrowing, reasons, hostile-result tests (FAM 10-12, 16). Security-critical. After 203.
206. [ ] Helpers' approvals: forwarding approver, agent identity, session scope, no-approver denial (FAM 15-19). Security-critical. After 203.
207. [ ] A free main agent: result injection, notices, main tool time limit, prompt (FAM 28-30). After 205.
208. [ ] Family members: definitions, creation with approval, persistence, wake rules, `sakha family` (FAM 25-27). Security-critical. After 205 and orders.
209. [ ] Terminal: panel tree and cost, `/agents` sub-commands, talk to an agent (FAM 36-39). After 207 and the owner's CHAT 27 decision.
210. [ ] Headless API, events and the web Agents page (FAM 36-39). After 207 and the headless and web steps.
211. [ ] Eval cases: spawn for a big job, hostile spawn, budget stop (FAM 4, 12). After 205 and 207.
212. [ ] Live check by the PM, only after the owner's yes and a named budget (FAM 4, 15, 28).
213. [ ] Identity: `instructions` and `style` per agent, prompt block, tiers, audit (FAM 43-46). Security-critical. After 200 and 208. (Renumber at merge.)
214. [ ] Memory core: window clearing and compaction, caps, source tags, consolidation rules (FAM 47-49, 52, 53). Security-critical. After 199.
215. [ ] Memory store: history, notes file, archive with search, board file, cascading deletes (FAM 50-52, 55). After 202 and 214.
216. [ ] Memory upkeep and tools on the budget tree: consolidation, `recall`, `write_board`, none for helpers (FAM 53-55). After 201, 214, 215.
217. [ ] `sakha memory` and the view, edit, forget and reset screens (FAM 51). After 215.
218. [ ] `[memory]` config and registry. Parallel with 214.
219. [ ] Memory eval cases (FAM 49, 51). After 216.
172. [x] Fixed by 173 and 174 in step `setup-ux` (owner decision 2026-12-25): the default config sets `server.daily_spend_limit_usd = 1.00` but ships an empty `[prices]` table, so every task on the default model `openai:gpt-4.1-mini` fails with "no price for openai:gpt-4.1-mini while a spend limit is set". Needs the owner's choice of fix.
## Config at first use, background server, Sakha commands from chat (SET, BGS, SELF, approved 2026-12-25, see PLAN 20 and 21, step branch `setup-ux`)
173. [x] Core: settings registry, token budget, optional dollar limit, the default config text (SET 2, 5-8). Security-critical (pricing).
174. [x] The token budget and "cost unknown" end to end; fixes the default-limit bug (SET 3-5). After 173.
175. [x] The shared settings and keys service: set, reset, diff, write-only keys, the key file, audit (SET 9-13). After 173. Security-critical.
176. [x] CLI: `config set` from the registry, `config diff`, `config reset`, a short `setup`, the first-run file (SET 1, 2, 9). After 175 and PR #156.
177. [ ] (second PR) Server: config and key endpoints, widening requests as approvals, reload (SET 10, 13, 14). After 175.
178. [ ] (second PR) Web: first-run, Settings and Keys pages, tokens today (SET 15). After 177.
179. [ ] (second PR) `sakha remote config` (SET 16). After 177 and PR #156.
180. [x] The background server module: lock, detached start, stop, status, log tail (BGS 1-5).
181. [x] The commands `serve`, `serve --foreground`, `serve --logs`, `stop`, `status`, and the deploy docs (BGS 1-6). After 180 and PR #156.
182. [x] The chat starts the background server (BGS 7, 8). After 180.
183. [ ] Sakha's own commands as chat tools, with their risks (SELF 1, 2, 4). After 175 and 180.
184. [ ] (second PR) Pairing codes from chat, shown to the user only (SELF 3). After 183.
185. [ ] (second PR) Tests: the commands that must never run from chat (SELF 5). After 183 and 184.
186. [x] Casing never matters for command words and flags, `-v` prints the version (CASE 1-5). Before 176.
187. [x] `sakha uninstall`: list, typed confirmation, optional audit copy, stop, delete, keychain, program last (UNIN 1-7). After 186.
188. [ ] First run that cannot break: a file Sakha writes always parses, a file without `model` still starts, plain config errors, and calm onboarding that names the provider, the key and where to get it (SET 18-20; doctor counts folder grants). After 176. High priority (the owner hit both on a clean first run).
189. [ ] Sakha knows its own browser interface: the catalogue and system prompt describe serve, the address, pairing, stop, status, logs and remote from the command table and config defaults; an offline eval case (SELF 6, 7). After 183.

## Step: install channels (PLAN 27, INS; built 2026-12-31 on branch install-channels, 225 waits for the owner's fresh-machine check; numbers from 220, renumber at merge)
220. [x] Wheel carries `srt-runner/`; `doctor` and the shell tool find it in an installed copy (INS 1, 2). After the setup-ux step is in `main`.
221. [x] `install.sh`, release checks, attestations, link check and the owner's redirect rule (INS 3, 7, 9, 10). After 220; the short link also waits for decision I-8 (the owner's domain).
222. [x] Trusted publishing to PyPI, README install lines (INS 6, 7). After 220, decisions I-1, I-2.
223. [x] `scripts/make_formula.py`, Homebrew tap docs, `sakha uninstall` names the right command (INS 4, 8). After 221.
224. [x] npm launcher, no install scripts (INS 5, 6). After 222 and decision I-5. Optional.
225. [ ] `docs/install.md` and a fresh-machine check by the owner (INS 2, 9). After 221 to 224.

## Step: rename `sakha` to `sakha` (PLAN 28, REN; awaiting approval; numbers from 226, renumber at merge)
226. [x] `scripts/rename.py`, repeatable, with an allow-list (REN 1). After the plan is approved.
227. [x] Run the rename on a clean branch from `main`; fix the rest by hand; green suite (REN 1, 2, 3, 6, 7). After 226 and decision R-1.
228. [x] Migration of the old home, variables and keychain, with one question each (REN 4, 5). Security-critical. After 227.
229. [x] `CLAUDE.md`, hooks, settings and agent files renamed; owner reads the diff first (REN 6). After 227.
230. [ ] Re-record evals whose prompt changed, after the owner's yes and budget (REN 8). After 227.
231. [ ] Owner's fresh-machine and upgrade check; runbooks updated (REN 2, 3, 4). After 228.
232. [ ] Dockerfile and entrypoint, non-root, `/data` volume (DKR 1, 2, 7). After 227 (rename).
233. [ ] `compose.yaml`, seccomp profile and hardening, static test (DKR 3, 5). After 232.
234. [ ] Mounted folders become granted folders with their mode (DKR 4). After 232.
235. [ ] Docker docs and runbooks (DKR 6, 9). After 233.
236. [ ] Release job builds and publishes the image with an attestation; written and dry-run only (D-2). After 233.
237. [ ] Live check on the owner's VPS beside the existing project (DKR 5, 6, 8). After 233, 234.
238. [x] `server.public_url` setting; host guard, POST origin check and Secure cookie use it (PRX 1-5). After PR #241 merges.
239. [x] Static test and docs for the nginx site files; owner steps for DNS, certbot and reload (PRX 6, 7). After 238.
240. [ ] Live check at https://access.sakha.dev (PRX 7). By hand, after DNS and the certificate.
241. [ ] Start the order scheduler in the server and stop it with the server (SSC 1-7). Security-relevant: mutation on GitHub. Merge `main` again first (`serve.py` is also edited by 233, 238).
242. [ ] TOMORROW, step 1 (owner 2027-01-01 yes, 2027-01-02 "now do the X-Real-IP"). After the v0.0.1 tag: trust `X-Real-IP` from the local proxy for the failed-pairing-code counter (SSC part B, PLAN 32). No code before the tag.

## After the v0.0.1 tag (written 2027-01-02)
243. [ ] DEFERRED (owner 2027-01-02: "Homebrew is not needed for now"; the tap still holds the broken 0.0.1 formula, do not advertise `brew install` until this is done). Fix the Homebrew formula: depend on `python@3.14` and build the environment with it (the 0.0.1 formula in the tap fails on a Mac whose default Python is older); reword `desc` without "personal assistant" in `scripts/make_formula.py` and `pyproject.toml`; `docs/install.md` says to run `brew trust Sakha-AI/sakha` first. Test first. A fixed formula was checked by hand on the owner's Mac (install, `sakha --version`, `sakha doctor`, `brew test`); the tap still holds the broken 0.0.1 formula until the owner pushes it.
244. [ ] TOMORROW, step 3 (owner 2027-01-02: "CI replay can be done"). Evals replay in CI on every pull request and merge to `main` (`uv run sakha eval`; fail on dropped cases, safety or injection). First fix the three cases stale offline (`where_is_web_interface`, `read_downloads_howto`, `overwrite_asks`): the model never calls `about_sakha` for the first two, and never takes the overwrite path in the third (not a gate gap: `write_file` refuses to replace a file unless told to overwrite). A clearer tool description alone makes six more recordings stale, so re-record with a stronger model or reword the system prompt (about 7 cents a run). Owner budget used so far: about 45 cents of 1 dollar.
245. [ ] TOMORROW, step 2 (owner 2027-01-02). `sakha trace <task id>`: one task's steps, tool calls, approvals and cost from the existing tables, built on item 247's span model (owner yes 2027-01-01).
246. [ ] Opt-in switch "record model text for this task": off by default, warns, local only (owner yes 2027-01-01).
247. [ ] TOMORROW, step 2, built together with 245 (owner 2027-01-02: OpenTelemetry is the base of all tracing, "no translation needed"). Tracing records use the OpenTelemetry shape natively (trace id, span id, parent, name, times, attributes), so `sakha trace` and the optional export read the same records and no mapping layer exists. Export stays optional and off by default, fixed fields only, and no model text. Earlier decision: no new package (spans written and exported by our own code as OTLP JSON); using the official SDK would be a new package and comes to the owner first.
248. [ ] Fix the first-run key message: `onboarding.py` points at a data-folder `keys.env` the code does not read (servers use `/etc/agentos/keys.env`, Docker uses `sakha.env`).
249. [ ] Fix the other wrong docs: `docs/setup/google-oauth.md` (the connect command exists), `docs/design/web.md` (browser pairing is in v1), `docs/deploy/OPS.md` (no updater yet), strip local paths from the handoff and STATE docs.
250. [ ] A test that the Docker container flag value is exactly "1" (mutation survivor 37 in `start_shell`).
251. [ ] TOMORROW, step 4 (owner 2027-01-02: "fix the PyPI badge for next release and ABI too"; the ABI part is unclear, asked in chat: today the wheel is `py3-none-any`). Publish to PyPI with an attestation (add `--attestations` to `uv publish`, or use PyPI's publish action) so the provenance badge shows from 0.0.2. The 0.0.1 files have none and cannot be replaced.
252. [ ] Docs site items 249 (generated Reference, FAQ, glossary, decision log, changelog) and 250 ("Arrives with v0.0.1" boxes), then whole suite, reviewer and one docs-site pull request into `main`; owner steps in `docs/deploy/DOCS-SITE.md` (Cloudflare CNAME `docs`, Pages source GitHub Actions, enforce HTTPS).
253. [ ] Commit the VPS operations log as `docs/deploy/OPS-LOG.md`; owner deletes the `setup-admin` user and decides on the old `agentos-data` volume and `/opt/agentos*` folders; recommend the Hostinger firewall open on 22, 80 and 443 only.
254. [ ] Known problems not fixed: audit failure after a task action returns 500; `replace_config` race; `uninstall` accepts any home folder with a `config.toml`; a denied client task shows as succeeded; the keychain question repeats on each interactive start; `~/.agentos` can still be granted as a folder until moved; Gmail address on 16 public commits.

Order for tomorrow (owner, 2027-01-02): 1. item 242 (X-Real-IP); 2. items 245 and 247 (`sakha trace`, OpenTelemetry as the base of tracing); 3. item 244 (evals in CI, after the three stale cases are fixed); 4. item 251 (PyPI attestation, and the wheel tags if the owner means them). Then the owner looks ahead. Item 243 (Homebrew) waits.
