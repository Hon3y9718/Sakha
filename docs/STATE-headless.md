# State: headless (build step 4)

Branch `headless`, created from `origin/cli` on 2026-12-23. PM notes so a new session can resume.
Plan: PLAN "Headless server (SRV)", SRV 1-39; items 45, 56, 57, 58, 65, 68, 69, 70, 75, 76, 94.

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 45 | devices, codes, hashed tokens, revoke, store, failure limiter | headless-devices | #51 | merged |
| 56 | pending approvals for devices, desktop and phone channels | headless-pending | #57 | merged |
| 57 | prices, cost in logs, spend limit, `[server]` and `[prices]` config | headless-prices | #54 | merged |
| 58 | Linux sandbox on the VPS | | | waits for the user's VPS |
| 65 | HTTP API: auth, pairing, tasks | headless-api | #58 | merged |
| 68 | approvals and event stream routes | headless-events | | running |
| 69 | metrics, health, monitor text (command registered in 70) | headless-metrics | | running; merge after 68 |
| 70 | `agentos serve`, `agentos devices`, `agentos monitor` | | | waits for chat PR #56 into cli (runtime.py), then merge cli in |
| 75 | `agentos remote` | | | after 68, 70 |
| 76 | deployment, credentials, `serve --check` | | | after 58, 70 |
| 94 | live end to end on the VPS | | | the user, last |

Notes:
- Chat's agents panel (20g) did not change `core/approval.py`, so 56 starts now.
- Voice (PR #41 on `voice`) already changes `core/config.py` and `core/task.py` ahead of the build order; 57 adds whole new sections at the end of `Config`, so the merge into `main` is an append.
- `cli` merged in 2026-12-23 (web interface plan, WEB 1-24, items 121-128). When 65 (tasks API) and 68 (event stream) are both merged here, send the user a one-line note so the web PM can start. Keep `server/app.py` route mounting one line per module and `UserChannel` a plain enum, so web adds one line and one `web` value.
