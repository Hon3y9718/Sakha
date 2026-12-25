# State: connectors, Part A (the generic MCP client)

PM notes for `connectors`, so a new session can resume. TODO (items 100-113, 142, 156, 158) is the list of record; scope in PLAN "Part A resumed".

Branch `connectors`: `main` merged in 2026-12-25 with `main`'s tree taken whole. Max 2 workers at once; mutation runs one at a time (lock folder `/private/tmp/agentos-mutmut.lock`).

| Item | Branch | PR | State |
|---|---|---|---|
| 101 core rules, delete-class names | connectors-101-rules | #134 | merged 2026-12-25 (143 tests; no survivors in risk rule or delete-class check; wording survivors accepted) |
| 102 core message reader | connectors-102-message-reader | #135 | merged 2026-12-25 (77 tests; 39 survivors accepted: wording, pyright-caught, no-op) |
| 100 runner session | connectors-100-runner-session | #142 | merged 2026-12-25 (22 Python and 8 node session tests; survivors wording or equivalent) |
| 156 core question rules | connectors-156-question-rules | #143 | merged 2026-12-25 (65 tests; accept/refuse logic no survivors) |
| 103 store fingerprints | connectors-103-fingerprints | #145 | merged 2026-12-25 (13 tests; survivors wording) |
| 106 config | connectors-106-config | #144 | merged 2026-12-25 (61 tests; folder check 1 equivalent survivor; pydantic validators covered by tests only) |
| 142 one client, stdio and HTTP | connectors-142-client | #149 | merged 2026-12-25 (66 tests; 59 survivors accepted: wording, equivalent) |
| 107 servers as tools | connectors-107-servers-as-tools | #150 | merged 2026-12-25 (81 tests; ~37 survivors accepted, none in risk, approval, delete-class or review) |
| 158 question screen | connectors-158-question-screen | #147 | merged 2026-12-25 (11 core, 9 CLI tests; 4 equivalent survivors). 107 calls `server_question_asker.get().ask(server, question)` |
| 112 cli connectors | connectors-112-commands | #148 | first half merged 2026-12-25 (42 tests); second half (review, kill switch, `/connectors`, `/status`) running as connectors-112-chat (add, list, enable, disable, remove, secret); review, kill switch, `/connectors`, `/status` after 107 |
| 113 invariant tests | connectors-113-invariants | #151 | merged 2026-12-25 (12 tests, 5 property; no bug found) |

Not in this step: Part B (Google, 143-147), Part C (116, 117, 120), live 118 (owner's yes).
Salvage: uncommitted files of the paused session sit in `.claude/worktrees/agent-ab630ed0431296da2` (101), `agent-aa3f620ed29d87821` (102), `agent-af0b5d842b28e6163` (100) and `agent-ad13568a49e721381` (hands client, for 142).

Notes: the session restarted 2026-12-25 mid wave 1; workers resumed from their worktrees. mutmut's whole-suite stats run can segfault in sqlite inside a chat test (`tests/support/chat.py` via `store/database.py`); workers narrow the test selection for their run only. Look at it before the final sweep (item 24).
- `tests/cli/test_orders.py::test_sched_23_the_chat_stop_pauses_every_order_and_cancels_runs_in_progress` times out in some worktrees and passes in others on the same commit; look at it in the whole-suite run.
- For 107: launcher starts must set `npm_config_cache` / `UV_CACHE_DIR` to the connector's state folder (where `add` fetched the package) and run offline. The fetch's sandbox config has only run against the fake runner; try it in the live check (118).
- 2026-12-25: `main` merged into `connectors` (config writer, debug export, remote, the order-run fix). The connector commands now write through main's config writer, changing only their own `[connectors.mcp.<name>]` table. Whole suite after the merge: 5269 passed.
