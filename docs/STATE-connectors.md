# State: connectors, Part A (the generic MCP client)

PM notes for `connectors`, so a new session can resume. TODO (items 100-113, 142, 156, 158) is the list of record; scope in PLAN "Part A resumed".

Branch `connectors`: `main` merged in 2026-12-25 with `main`'s tree taken whole. Max 2 workers at once; mutation runs one at a time (lock folder `/private/tmp/agentos-mutmut.lock`).

| Item | Branch | PR | State |
|---|---|---|---|
| 101 core rules, delete-class names | connectors-101-rules | | wave 1 |
| 102 core message reader | connectors-102-message-reader | | wave 1 |
| 100 runner session | connectors-100-runner-session | | wave 2 |
| 156 core question rules | connectors-156-question-rules | | wave 2 |
| 103 store fingerprints | | | wave 3 |
| 106 config | | | wave 3 |
| 142 one client, stdio and HTTP | | | wave 4 |
| 107 servers as tools | | | wave 5 |
| 158 question screen | | | wave 6 |
| 112 cli connectors | | | wave 6 |
| 113 invariant tests | | | wave 7 |

Not in this step: Part B (Google, 143-147), Part C (116, 117, 120), live 118 (owner's yes).
Salvage: uncommitted files of the paused session sit in `.claude/worktrees/agent-ab630ed0431296da2` (101), `agent-aa3f620ed29d87821` (102), `agent-af0b5d842b28e6163` (100) and `agent-ad13568a49e721381` (hands client, for 142).
