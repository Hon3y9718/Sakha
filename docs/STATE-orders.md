# State: standing orders (step 3, branch `orders`)

Item numbers are those of the merged plan (PLAN "Standing orders (SCHED)", TODO 44, 55, 63, 64, 77, 81).
`orders` contains `main` (step 1, PR #2). PLAN, TODO and DECISIONS are kept on this branch.

| Item | What | Status | PR |
|---|---|---|---|
| 44 | schedule language, `core/schedule.py` (SCHED 1-4) | merged 2026-12-24, suite 2974 passed | #44 |
| 55 | orders, task origin, order store (SCHED 5-8) | merged 2026-12-24, suite 3035 passed | #82 |
| 63 | which orders run now, `core/scheduler.py` (SCHED 11-15), plus last-resume time in `store/orders.py` | worker running, branch `orders-63-scheduler` | |
| 64 | approvals in order runs (SCHED 16-19) | waits for 55 and headless item 56 (`core/approval.py`) | |
| 77 | scheduler in the chat, `[orders]` config, kill switch (SCHED 20-23) | waits for 63, 64 and 74 | |
| 81 | `agentos orders` and `/orders` (SCHED 9-10, 24-25) | waits for 75 | |

Limits for this session: at most 2 workers at once, keep machine load low.

PM decisions are in docs/DECISIONS.md (2026-12-24 lines for items 44 and the next items).
