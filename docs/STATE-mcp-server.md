# State: mcp-server (build step 6, with the server pieces it needs)

Branch `mcp-server`, created from `origin/main` (ebbee2a) on 2026-12-25. PM notes so a new session can resume.
Plan: PLAN Part C (CONN 52-63) and its PM details, MOB 3, 8, 9, DBG 6, 9, WIZ 13. Items 79, 116, 117, 153, 134; live 120 after the owner's yes.
At most 2 workers at once; one mutation run at a time, per function.

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 79 | late approval answers name the channel or say expired; `remote approvals` shows it | mcp-server-79-late-answers | #169 | merged |
| 116 | client tasks wait for the user's yes, per-client limit, `waiting` in the task view | mcp-server-116-client-tasks | #175 | reviewed, code accepted; blocked on the owner's yes to add a device yes step to 4 existing client-task tests (asked 2026-12-25) |
| 117 | `POST /mcp` on the server, `GET /me`, the `agentos mcp` pipe | mcp-server-117-bridge | | running, branched from 116 (draft PR until 116 merges) |
| 153 | debug zip over the API and the web button | mcp-server-153-debug-route | | running |
| 134 | `agentos pair` with code and QR | mcp-server-134-pair | | after 117 (`cli/commands.py`, `usage.py`) |
| 120 | live: Claude Code as a caller | | | prepared only; waits for the owner's yes, model and budget |

Coordination: `setup-ux` changes `cli/commands.py`, `usage.py`, `serve.py`, `core/config.py` and web settings and is not in `main` yet; keep our edits there to a few lines and merge `origin/main` often.

Notes:
- `server.max_tasks_per_client` is not added to `config set` (no criterion asks; the settable list is an exact-list test).
- The mutmut `also_copy` list misses some newer CLI modules; `setup-ux` has a fix pending, so it is left alone here.
- Mutation runs take the shared lock `/private/tmp/agentos-mutmut.lock` (owner's rule: one run at a time on the machine).
