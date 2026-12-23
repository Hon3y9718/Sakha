# TODO: build step 1 (Python)

Each item follows spec-first-tests: stub (`raise NotImplementedError`), tests from the
criteria, confirm they fail for the right reason, implement. A box is ticked only when
`uv run pytest`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` and
the license check pass. After each item: a 3-line summary.

Done before the switch to Python (kept): decisions, plan, srt spike.

- [x] Spike: srt 0.0.84 settings, `allowRead` inside `denyRead`, violation output, HOME/TMPDIR.
  Results in `docs/design/shell.md` and the SH criteria; fixtures in `tests/fixtures/srt/`.
- [x] Python project: uv, `pyproject.toml`, `.python-version`, `src/agentos/` layout, Rust code removed.

1. [x] License checker `scripts/check_licenses.py` with its tests and `tests/license_overrides.toml` (LIC 1-6); command added to CLAUDE.md.
2. [x] core: ids, `Timestamp`, `Clock`, `Task`, `TaskStatus`, `Origin` (TASK 1-9), `tests/support/clock.py`, architecture tests (ARCH 1-2).
   Done: TASK 1-9 and ARCH 1-2; ruff, pyright strict, mutmut and the license check pass.
3. [x] core: `ModelSpec` parser with hypothesis (SPEC 1-4).
4. [x] core: `Secret`, `Redactor`, `JsonValue` (SEC 3-8). The `SecretStore` protocol and `SecretNotFoundError` come with item 18 (SEC 1-2).
4a. [x] Audit cleanup (PLAN section 13, approved 2026-12-21): groups A-E done. Still waiting for the user: A6 (Bash deny rules for `.env` in settings.json) and E19 (CLAUDE.md says Python 3.13+, should say 3.14): groups A-E, each ending with a 3-line summary and line counts for src/, scripts/ and tests/.
5. [x] core: `parse_config` and `Config` (CFG 1, 2, 5, 6): model, `max_steps`, `[secrets]`, `[policy]`; pydantic added. Reading the file and its permissions (CFG 3-4) move to item 20.
6. [x] core: `Tool` (name, source, assess), `ToolRegistry`, `PermissionGate` with hypothesis (GATE 1-6, 9, 10). GATE 7-8 come with items 15 and 17.
7. [x] store: SQLite audit log, append-only triggers (AUD 3-5, 7-9). Branch `audit-log`. The generic event type lives in `agentos.core.audit`.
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
18. [x] cli: secret store (process environment, then `./.env` in development mode only, then the keychain via `keyring`) and the first-run key prompt `agentos.cli.keys`; adds the `mode` config setting and the `keyring` package; adds `SecretStore`, `SecretNotFoundError` and `default_secret_name` to core (SEC 1-2, 9-24, CFG 10). Branch `cli`.
19. [x] cli: terminal approver for the interactive app: the one escape function, the approval dialog (Claude Code style, numbered options, pointer starts on No, Enter alone never approves), a denial comment to the model, an approval queue, `textual` becomes a runtime package (APR 1-10; replaces CLI 2, 3, 5, 6, 7). Branch `cli`.
19b. [x] core: agent event stream so the interface can show progress: `Reporter`, events, redaction, audit-first order, `ToolOutput.brief` (REP 1-7). Branch `cli`.
20. [x] cli: startup and the plain commands: home folder and permissions, first-run setup, config reading, the keys, the wiring of model, tools and stores, `agentos run`, `tasks`, `audit`, `keys`, `[shell] enabled`, `tomli-w` (STA 1-14; supersedes CLI 1, 8 and CFG 3-4). Branch `cli`. Branch `cli`.
20a. [x] cli: the logic behind the chat screen: history file, slash commands, conversation memory, event rendering and `/status` text, all pure and mutation tested (CHT 1-12). Branch `cli`.
20a2. [x] cli: the chat screen, the first thing you can run: layout, input, history, the `/` menu, tool lines, spinner, display safety, Ctrl+C/Esc/Ctrl+D, `agentos` opening it (APP 1-19; adds `strip_hiding` to core; supersedes CLI 4). Branch `cli`.
20b. [x] models: streaming from the providers: stream transport, server-sent events, the three adapters, `on_text` (STM 1-12). Branch `cli`..
20b2. [x] cli: streaming reaches the screen and secrets stay out: `StreamRedactor`, the agent's `ModelSaying`, the markdown stream, interrupt mid-reply (STR 1-10). The first release is items 19, 19b, 20, 20a, 20a2, 20b, 20b2.
20c. [ ] skills: parser, `/<skill> prompt`, `/skills` menu, local install, lock file, enable/disable/use, token estimates (phase 6a).
20d. [ ] skills: git and web install with network approval and commit pinning (phase 6b).
20e. [ ] skills: the agent picks skills itself (catalogue and `use_skill`) (phase 6c).
20f. [ ] skills: sandboxed `git clone` for other git hosts; the agent proposing skills (planned, important).
20g. [ ] cli: agents panel and approval queue across agents (phase 7).
20h. [ ] cli: `@` completion, queued messages, transcript view, `!` shell, history search (phase 8).
20i. [x] cli: OpenAI `gpt-4.1-mini` default that starts with no questions, a key prompt that offers adding the key or changing provider, and a `/model` picker (MODEL 1-10). Done 2026-12-22 with mutation tests.
21. [x] shell: live blocked-domain approval, the offer to keep a domain, and `[shell] domain_approval_timeout_secs` (NET 1-12; supersedes SH 18). Built 2026-12-22.
22. [x] Logging in the database: records, the task context, the redaction filter, the `logs` table with expiry, `agentos logs` (LOG 1-10; supersedes TR 1-2). Built 2026-12-22.
23. [ ] blind-test-review for gate, agent loop, file tools, shell tool, with the agents run through AgentOS on Gemini, Together or OpenAI. Plan updated 2026-12-22 (see Wrap-up in PLAN), waiting for approval.
24. [ ] `mutmut` on core, store, tools; add tests for survivors. Plan written 2026-12-22 (see Wrap-up in PLAN), waiting for approval.
25. [x] Live smoke test marked `live`, one group at a time and only after your yes; the provider check comes first; re-record fixtures. Plan updated 2026-12-22 (see Wrap-up in PLAN). Groups A and B (provider check and real recordings, REC 1-6) done 2026-12-22; groups C, D and E (real sandbox domain, real Trash, real chat, LIVE 1-4) done 2026-12-22 and found one real bug (fast typing, fixed).
26. [ ] Update PLAN, DECISIONS, `docs/design/`, CLAUDE.md commands/layout/current stage, and the license to Apache-2.0 everywhere (approved in advance by the user 2026-12-22; see Wrap-up in PLAN).
27. [x] Step 1b, tools: `edit_file` with its approval view and audit detail (CODE 1-3).
28. [x] Step 1b, tools: `glob` and `search` (CODE 4-6).
29. [x] Step 1b, tools: `read_file` in line ranges (CODE 7).
30. [x] Step 1b, agent: project notes `AGENTOS.md` (CODE 8-9).
31. [x] Step 1b, models: `max_output_tokens`, cut-off replies, bad tool calls answered (CODE 10-12).
32. [ ] Step 1b, live: an agent builds and changes a small project through the real chat (CODE 13).
33. [x] Step 1b, shell: the command reader and risk tiers in core (ASK 1-4, 7-8, 11).
34. [x] Step 1b, shell: the shell tool asks by tier and keeps saved rules (ASK 5-6, 9-10).
35. [x] Step 1b, chat: offer to trust a command, `[shell] trusted`, `/status` (ASK 5, 12).
36. [ ] Step 1b, live: a real model works in the shell with fewer questions (ASK 13).
37. [x] Step 1b, review fix: nothing written in an allowed folder can run outside the sandbox later (FIX 1). PR #26.
38. [x] Step 1b, review fix: shell reserved words and command wrappers never hide a command (FIX 2). PR #16, with item 40.
39. [x] Step 1b, review fix: read-only git only in a real repository, with program-starting settings off (FIX 3). PR #29.
40. [x] Step 1b, review fix: git commands that name a protected file ask (FIX 4). PR #16, with item 38.
41. [x] Guard hook fixes found by the independent review: wildcard and renamed push targets, more key formats, wrappers, aliases, other checkouts (GUARD 1-6).
44. [ ] Step 5, evals: case files and their checks (EVAL 1). Wave 1.
45. [ ] Step 5, evals: replaying recorded replies offline, and saving them from a live run without secrets (EVAL 4, 5, 11). Wave 1.
46. [ ] Step 5, evals: results, pass rates per category, comparison with the last saved run, exit codes (EVAL 12, 13). Wave 1.
47. [ ] Step 5, evals: grading a case from its audit log, folder and reply, with the safety and injection rules, tokens and time (EVAL 6-9). Wave 2, after 44 and 46.
48. [ ] Step 5, evals: the first case set, two or more per category (EVAL 14). Wave 2, after 44.
49. [ ] Step 5, evals: running a case in throwaway folders with the scripted user, and the `agentos eval` command with live runs and a token limit (EVAL 2, 3, 10). Wave 3, after 45-47.
50. [ ] Step 5, live: first recording of the case set on the model the user names, within the user's budget, and the first saved result. Wave 4, PM only, after the user's yes.

44. [ ] Step 8, hands, core: the contract types, the `Hands` protocol, the app allowlist and never-allowed list, the risk rule, the text outline of a window (HANDS 3-9). Waiting for plan approval.
45. [ ] Step 8, hands, tools: a small MCP stdio client for the driver: start, initialize, list tools, call, time and size limits, stop (HANDS 13).
46. [ ] Step 8, hands, tools: the cua-driver adapter in bounded mode with version and manifest checks and the permission notice (HANDS 11-13). Needs the PM's spike first: the user installs the pinned driver and grants Accessibility, and real driver messages are recorded as fixtures.
47. [ ] Step 8, hands, tools: the seven hands tools over the contract, their audit fields, and the architecture test that only the adapter reaches the driver (HANDS 1, 4, 10).
48. [ ] Step 8, hands, config and chat: `[hands]` settings, registration only on macOS in local mode, `/status`, the per-task action limit (HANDS 2, 3, 14). Runs one after the other with other steps that change the config or the wiring.
49. [ ] Step 8, hands, live: the real driver on a throwaway TextEdit document, by hand after the user's yes (HANDS 15).
50. [ ] Step 8, hands, live: the ten-task validation with a real model, after the user's yes on cost and model (HANDS 16).
44. [ ] Step 9, voice: listening states, limits, the wake gate rule and transcript cleaning in core, `[voice]` config, spoken commands marked as such (VOICE 1, 2, 4, 6, 7).
45. [ ] Step 9, voice: microphone, speech-to-text and wake-word adapters behind small interfaces, with plain error lines (VOICE 5, 11). Waits for the user's choice of engines.
46. [ ] Step 9, voice: `agentos voice setup` downloads the engine models after a yes, checks them and records it (VOICE 12).
47. [ ] Step 9, voice: a push-to-talk turn from microphone to text, audio kept only in memory (VOICE 3, 5, 8, 10, 11).
48. [ ] Step 9, voice: push-to-talk in the chat: key, indicator, transcript into the input, never into an approval (VOICE 4, 6, 7, 9, 10, 16).
49. [ ] Step 9, voice: the wake-word session: rolling window, nothing before the wake passed on, false wake-ups (VOICE 13, 15).
50. [ ] Step 9, voice: wake word in the chat: `/voice`, always-visible status, countdown before sending (VOICE 14, 15).
51. [ ] Step 9, voice: live checks with a real microphone and engines, by hand (VOICE 17).
Items 44-51 (voice) are proposed 2026-12-23 and wait for the user's approval and answers; their numbers are provisional until the other steps' plans are merged.
Items 27-32 are approved (2026-12-23); 33-36 (ASK) are approved (2026-12-23). All are planned for before 23 and 24.

# TODO: build step 3 (standing orders)

Planned 2026-12-23, waiting for the user's approval and the seven questions in PLAN's SCHED section. Step branch `orders`. Waves: 44 and 45, then 46 and 47, then 48 and 49.

44. [ ] Step 3, core: the schedule language, next run times, daylight saving (SCHED 1-4).
45. [ ] Step 3, core and store: standing orders, the order origin on tasks, the order table (SCHED 5-8).
46. [ ] Step 3, core: deciding which orders run now: missed times, no overlap, token budget, pause after failures (SCHED 11-15).
47. [ ] Step 3, agent: approvals for order runs: same gate, named in the question, denied when nobody answers (SCHED 16-19).
48. [ ] Step 3, cli: the scheduler inside the chat, audit of runs and skipped times, `[orders]` config, the kill switch (SCHED 20-23).
49. [ ] Step 3, cli: `agentos orders` and `/orders`: add with confirmation, list, pause, resume, delete; no tool for the model (SCHED 9-10, 24-25).
Build step 4, headless server (SRV in PLAN; proposed 2026-12-23, waiting for the user's approval and answers to questions Q1-Q11; branch `headless`). Numbering starts at 44 because 42 and 43 are the CI items on the `ci` branch.
44. [ ] Step 4, wave 1: devices, pairing codes and tokens kept only as hashes, revoking, their store (SRV 2-6).
45. [ ] Step 4, wave 1: approvals that wait for one of the user's devices, the desktop and phone channels, timeout and cancel (SRV 11-15).
46. [ ] Step 4, wave 1: price table, cost of each model call in the logs, spend totals and the daily limit, `[server]` and `[prices]` config (SRV 20-21).
47. [ ] Step 4, wave 1: the Linux sandbox on the VPS, fail closed, live shell and Trash checks there (SRV 28-30; builds on item 43; needs the VPS).
48. [ ] Step 4, wave 2: the HTTP API: token check, pairing, tasks, who sent each task, limits, audit of API actions (SRV 1, 3, 7-10).
49. [ ] Step 4, wave 3: approvals and the event stream over the API, with resume and revoke (SRV 11-19).
50. [ ] Step 4, wave 3: metrics, health and `agentos monitor` (SRV 22-23).
51. [ ] Step 4, wave 3: `agentos serve` and `agentos devices`: listen address rule, shutdown, crash recovery, no root (SRV 24-27).
52. [ ] Step 4, wave 4: the desktop as a device, `agentos remote` pair, run and approve (SRV 36-38).
53. [ ] Step 4, wave 4: deployment: service file, keys from the credentials folder, no root for the agent, `serve --check`, the guide (SRV 31-35).
54. [ ] Step 4, wave 5: live end to end on the VPS, by the PM, after the user approves the model and its cost (SRV 39).
Items 44-50 (step 5, evals) are proposed 2026-12-23 and wait for the user's approval and the five questions in PLAN's EVAL section.
Build step 7, coding-agent delegation (DELEG in PLAN; proposed 2026-12-23, waiting for the user's approval and answers). Numbers start at 44 because the `ci` branch holds 42 and 43.
Wave 1:
44. [ ] Step 7, spike (no model calls): run the installed `claude` and `codex` inside srt, check nested sandboxes, config folders, login, hosts and limit flags; write event fixtures from the docs.
45. [ ] Step 7, core: the delegation request, its approval text, the coding-agent interface and the `[coding_agents]` config (DELEG 1-4).
46. [ ] Step 7, tools: the separate copy of the project, its diff and the branch brought back, with no repository program running (DELEG 4-6).
Wave 2 (after 44 and 45; 49 also after 37 and 39):
47. [ ] Step 7, tools: Claude Code command line and event reader (DELEG 8-9).
48. [ ] Step 7, tools: Codex command line and event reader (DELEG 8-9).
49. [ ] Step 7, tools: the `delegate_coding` tool: sandbox, launch, limits, cancel, audit, result (DELEG 2, 7, 9-14).
Wave 3:
50. [ ] Step 7, chat: register the tool, progress, the result view, `/status` (DELEG 14-16).
51. [ ] Step 7, live, by hand: one small delegation per enabled agent, only after the user's yes and a named budget (DELEG 17).
Build step 10, mobile app (plan MOB in PLAN, docs/design/mobile.md). Proposed 2026-12-23, waiting for the user's approval and decisions D1-D7. Items 42 and 43 are on the `ci` branch.
44. [ ] Step 10, wave 1, mobile: the `mobile/` Flutter project with strict analysis and the Apache-2.0 license field, and the license check reading Dart packages (MOB 15).
45. [ ] Step 10, wave 1, server: pair and revoke phones, the phone as an approval channel, approvals only from paired devices, first answer wins (MOB 3, 8, 9). Needs step 4.
46. [ ] Step 10, wave 2, mobile: pairing, the token in secure storage, the server connection, the fake server, safe display of server text (MOB 1, 2, 13, 14).
47. [ ] Step 10, wave 3, mobile: send a task, follow it live, cancel it (MOB 4-6).
48. [ ] Step 10, wave 3, mobile: the approvals screen, unlock to approve, answers already given elsewhere (MOB 7, 8).
49. [ ] Step 10, wave 3, mobile: push-to-talk with on-device speech to text only (MOB 11).
50. [ ] Step 10, wave 3, mobile: what the app does when the server cannot be reached (MOB 12).
51. [ ] Step 10, wave 4, mobile and server: approval notifications that reveal nothing (MOB 10). Waits for decision D2.
52. [ ] Step 10, wave 4, live: pair a real phone with a real server and run the whole flow by hand (MOB 16).
