# State: connectors (build steps 2 and 6)

PM notes for the `connectors` branch, so a new session can resume. TODO (items 100-120) is the list of record.

Branch `connectors` from `origin/cli` at 104962a. Baseline suite: 2139 passed.

## Part A, the MCP client
| Item | Branch | PR | State |
|---|---|---|---|
| 100 runner long-running mode | connectors-100-runner-session | | running (wave 1) |
| 101 core connector rules | connectors-101-rules | | running (wave 1) |
| 102a core message reader | connectors-102-message-reader | | running (wave 1) |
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
