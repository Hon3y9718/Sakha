# State: standing orders (step 3, branch `orders`)

Item numbers are those of the merged plan (PLAN "Standing orders (SCHED)", TODO 44, 55, 63, 64, 77, 81).
`orders` contains `main` (step 1, PR #2). PLAN, TODO and DECISIONS are kept on this branch.

| Item | What | Status | PR |
|---|---|---|---|
| 44 | schedule language, `core/schedule.py` (SCHED 1-4) | merged 2026-12-24, suite 2974 passed | #44 |
| 55 | orders, task origin, order store (SCHED 5-8) | merged 2026-12-24, suite 3035 passed | #82 |
| 63 | which orders run now, `core/scheduler.py` (SCHED 11-15), plus last-resume time in `store/orders.py` | merged 2026-12-24, suite 3062 passed | #98 |
| 64 | approvals in order runs (SCHED 16-19) | blocked: headless item 56 is merged only in `headless`, not `main` | |
| 77 | scheduler in the chat, `[orders]` config, kill switch (SCHED 20-23) | blocked: needs 64 and voice item 74 | |
| 81 | `agentos orders` and `/orders` (SCHED 9-10, 24-25) | blocked: headless item 75 is merged only in `headless`, not `main` | |

Limits for this session: at most 2 workers at once, keep machine load low.

PM decisions are in docs/DECISIONS.md (2026-12-24 lines for items 44 and the next items).

## Resume here
No worker is running. Nothing more can start until `headless` is merged into `main`: then merge
`origin/main` into `orders` (resolve the task-origin overlap in `core/task.py`, `store/tasks.py`
and `core/agent.py`: keep both `Sender` and `FromOrder`), run the suite, and start 64 and 81 in
parallel. 77 also needs voice 74 in `main`. Mutation sweep note: the resume-time change in
`store/orders.py` was not mutation tested (the mutation tool crashed in SQLite).
