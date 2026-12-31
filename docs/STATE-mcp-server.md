# State: mcp-server (build step 6, with the server pieces it needs)

Branch `mcp-server`, created from `origin/main` (ebbee2a) on 2026-12-25. PM notes so a new session can resume.
Plan: PLAN Part C (CONN 52-63) and its PM details, MOB 3, 8, 9, DBG 6, 9, WIZ 13. Items 79, 116, 117, 153, 134; live 120 after the owner's yes.
At most 2 workers at once; one mutation run at a time, per function.

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 79 | late approval answers name the channel or say expired; `remote approvals` shows it | mcp-server-79-late-answers | #169 | merged |
| 116 | client tasks wait for the user's yes, per-client limit, `waiting` in the task view | mcp-server-116-client-tasks | #175 | merged |
| 117 | `POST /mcp` on the server, `GET /me`, the `agentos mcp` pipe | mcp-server-117-bridge | #184 | merged |
| 153 | debug zip over the API and the web button | mcp-server-153-debug-route | #178 | merged |
| 134 | `agentos pair` with code and QR | mcp-server-134-pair | #182 | merged |
| 120 | live: Claude Code as a caller | | | prepared only; waits for the owner's yes, model and budget |

Coordination: `setup-ux` changes `cli/commands.py`, `usage.py`, `serve.py`, `core/config.py` and web settings and is not in `main` yet; keep our edits there to a few lines and merge `origin/main` often.

Notes:
- `server.max_tasks_per_client` is not added to `config set` (no criterion asks; the settable list is an exact-list test).
- The mutmut `also_copy` list misses some newer CLI modules; `setup-ux` has a fix pending, so it is left alone here.
- Mutation runs take the shared lock `/private/tmp/agentos-mutmut.lock` (owner's rule: one run at a time on the machine).

## Remote (2026-12-26)
The `origin` remote vanished for a while (a mutation worker of another step removed it); the owner re-added it. Tests that call git must use a throwaway folder with absolute paths.

## Live 120 (prepared, not run; needs the owner's yes with a named model and a budget)
1. On the Mac: `agentos serve` (127.0.0.1), `agentos devices add claude-code --kind client`, redeem the code with `curl -s -X POST http://127.0.0.1:8765/pair -d '{"code":"..."}'` and keep the token in the shell only.
2. Add to Claude Code: `claude mcp add agentos --env AGENTOS_CALLER_TOKEN=<token> -- agentos mcp` (the token stays in Claude Code's own config; remove with `claude mcp remove agentos` after).
3. In Claude Code ask: "use agentos run_task to list the files in my notes folder"; expect the task id and "waiting for the user's yes"; approve the start from `agentos remote approvals` (desktop) or the web page; then a step that deletes a scratch file: deny it, and expect `task_status` to come back failed/denied, the file still there.
4. Check: `agentos audit <task id>` shows the client as the actor, the start question, the denial with the device; `task_status` of a chat task says "not found"; no token in `agentos logs`.
Model and spend: one task with an approved start and one with a denied step, about 6 model calls; propose `openai:gpt-4.1-mini` (the model the owner has approved) with a $0.50 cap; waits for the owner's yes.

## Live 120 steps for the owner (not run; owner said yes on openai:gpt-4.1-mini, $1 total cap)
Run these yourself, in this order. Nothing here reads .env; the key is already set up for agentos.
1. Terminal A: `agentos serve` (stays at 127.0.0.1:8765).
2. Terminal B: `agentos devices add claude-code --kind client` and note the code. Then `curl -s -X POST http://127.0.0.1:8765/pair -d '{"code":"CODE"}'` and keep the token it prints (shell only, not in files).
3. `claude mcp add agentos --env AGENTOS_CALLER_TOKEN=TOKEN -- agentos mcp`
4. In Claude Code: "use agentos run_task to list the files in my notes folder". Expect a task id and "waiting for the user's yes". Approve the start with `agentos remote approvals` or the web page. Then ask it to run a task that deletes a scratch file and DENY that step: `task_status` must say failed/denied and the file must still exist.
5. Check: `agentos audit TASK_ID` shows the client as actor, the start question and the denial; `task_status` for a chat task says "task not found"; `agentos logs` has no token.
6. Clean up: `claude mcp remove agentos` and `agentos devices revoke claude-code`.
Stop if the model cost nears $1 (about 6 calls expected).
