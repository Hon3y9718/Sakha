# State: standing orders (step 3, branch `orders`)

Item numbers are those of the merged plan (PLAN "Standing orders (SCHED)", TODO 44, 55, 63, 64, 77, 81).
`orders` contains `main` (step 1, PR #2). PLAN, TODO and DECISIONS are kept on this branch.

| Item | What | Status | PR |
|---|---|---|---|
| 44 | schedule language, `core/schedule.py` (SCHED 1-4) | merged 2026-12-24, suite 2974 passed | #44 |
| 55 | orders, task origin, order store (SCHED 5-8) | merged 2026-12-24, suite 3035 passed | #82 |
| 63 | which orders run now, `core/scheduler.py` (SCHED 11-15), plus last-resume time in `store/orders.py` | merged 2026-12-24, suite 3062 passed | #98 |
| 64 | approvals in order runs (SCHED 16-19) | merged 2026-12-24, 10 new tests, 1 mutant killed | #114 |
| 77 | scheduler in the chat, `[orders]` config, kill switch (SCHED 20-23) | merged 2026-12-25, mutation 281/312 killed | #121 |
| 81 | `agentos orders` and `/orders` (SCHED 9-10, 24-25) | merged 2026-12-24, 27 new tests | #111 |

Limits for this session: at most 2 workers at once, keep machine load low.

PM decisions are in docs/DECISIONS.md (2026-12-24 lines for items 44 and the next items).

## Resume here
Every item is merged. The PM runs the whole suite, ruff, pyright and the license check on `orders`, then
opened PR #128 from `orders` into `main` for the owner (2026-12-25). Mutation sweep notes: the resume-time change
in `store/orders.py` and `cli/orders.py` are left to the final sweep (item 24).
