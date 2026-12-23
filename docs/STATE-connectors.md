# State: connectors (build steps 2 and 6)

PM notes for the `connectors` branch, so a new session can resume. TODO (items 100-120) is the list of record.

Branch `connectors` from `origin/cli` at 104962a. Baseline suite: 2139 passed.

## Part A, the MCP client
| Item | Branch | PR | State |
|---|---|---|---|
| 100 runner long-running mode | connectors-100-runner-session | | paused, uncommitted: runner.mjs, protocol.mjs, tools/runner.py edited, tests/tools/test_runner_session.py new; was installing node_modules |
| 101 core connector rules | connectors-101-rules | | paused, uncommitted: core/connectors.py (237 lines) and tests/core/test_connectors.py written; checks and mutation not run |
| 102a core message reader | connectors-102-message-reader | | paused, uncommitted: core/mcp.py, tests/core/test_mcp.py, tests/fixtures/mcp/ written; tests passing, was starting mutation |
| 102b client transport interface | | | waits for 52 on `hands` |
| 103 store fingerprints | | | |
| 106 config | | | after 101 |
| 107 stdio servers as tools | | | after 100-103, 106 |
| 111 remote servers | | | after 107 |
| 112 cli connectors | | | after 107; shared cli files |
| 113 invariant tests | | | after 107 |

Parts B (Google, 104, 105, 108-110, 114, 115) and C (116, 117) not started: the user put a web interface step before them; wait for the coordinator's word. Pull `cli` into `connectors` before each wave. Live 118-120 need the user's yes.

## Shared-file notes
- `voice` PR #41 (voice-core) edits `core/config.py` and `core/task.py` on its own branch; expect a merge to resolve with 106 later.

## Paused 2026-12-23 (user: pause everything off the critical path)
Nothing merged yet; no PR open. Uncommitted work sits in these worktrees (not pushed):
- 101: `.claude/worktrees/agent-ab630ed0431296da2` (branch `connectors-101-rules`)
- 102a: `.claude/worktrees/agent-aa3f620ed29d87821` (branch `connectors-102-message-reader`)
- 100: `.claude/worktrees/agent-af0b5d842b28e6163` (branch `connectors-100-runner-session`)
On resume: pull `cli` into `connectors`, then restart each worker in its own worktree telling it to review its uncommitted files against the brief, finish checks and mutation, and open its PR. Next after them: 103 (store fingerprints), then 106 (config, after 101). 102b waits for 52 on `hands` (`hands-mcpclient` worktree exists).
