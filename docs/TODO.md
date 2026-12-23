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
37. [ ] Step 1b, review fix: nothing written in an allowed folder can run outside the sandbox later (FIX 1).
38. [ ] Step 1b, review fix: shell reserved words and command wrappers never hide a command (FIX 2).
39. [ ] Step 1b, review fix: read-only git only in a real repository, with program-starting settings off (FIX 3).
40. [ ] Step 1b, review fix: git commands that name a protected file ask (FIX 4).
41. [x] Guard hook fixes found by the independent review: wildcard and renamed push targets, more key formats, wrappers, aliases, other checkouts (GUARD 1-6).
Items 27-32 are approved (2026-12-23); 33-36 (ASK) are approved (2026-12-23). All are planned for before 23 and 24.

Build step 2, connectors (PLAN "Connectors (CONN)", proposed 2026-12-23, waiting for the user's approval and answers). Wave 1: 51, 52, 53 in parallel. Wave 2: 54, 55, 56 in parallel after 52. Wave 3: 57 and 58 in parallel. Wave 4: 59 by hand.
51. [ ] Step 2, connectors: Google sign-in logic: the sign-in address with PKCE and state, the one-shot local listener and the pasted address, the code exchange, refresh, revoke and the granted-scope check (CONN 2-5, 7).
52. [ ] Step 2, connectors: the Google transport: fixed hosts, safe ids, the bearer token kept in memory and refreshed, short error reasons, no token anywhere (CONN 6-8, 23).
53. [ ] Step 2, config: `[connectors] google` and the three Google secret names (CONN 1).
54. [ ] Step 2, connectors: Gmail search, read, draft, send with approval, trash with approval (CONN 12-15, 22, 24).
55. [ ] Step 2, connectors: Calendar list, create (asks when there are guests), update and delete with approval (CONN 16-18, 22, 24).
56. [ ] Step 2, connectors: Drive search, read, create, and update, trash and share with approval (CONN 19-22, 24).
57. [ ] Step 2, cli: `agentos connect google`, `disconnect`, `connections`, keychain storage and removal, audit of both, tool registration, `/status` (CONN 4, 7, 9-11, 25).
58. [ ] Step 2, tests: the connectors' risky calls always ask through the real gate, and text in mail, files or events never approves anything (CONN 26-27).
59. [ ] Step 2, live: the real Google account end to end, by hand after the user's yes (CONN 28).
