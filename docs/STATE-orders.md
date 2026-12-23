# State: standing orders (step 3, branch `orders`)

The `orders` PM keeps its notes here until the plan integration PR lands in `cli`. Until then
the plan's own item numbers (44-49, PR #21 `plan-standing-orders`) are used, and PLAN, TODO and
DECISIONS are not edited.

## Items

| Item | What | Status | PR |
|---|---|---|---|
| 44 | schedule language, `core/schedule.py` (SCHED 1-4) | running | |
| 46 | which orders run now, `core/scheduler.py` (SCHED 11-15) | waits for 44 (imports `Schedule`, `next_run`) | |
| 45 | orders, task origin, stores | waits for the `chat` extras (20g) in `cli` | |
| 47 | approvals in order runs | waits for 45 and the `chat` extras | |
| 48 | running orders in the chat, config | last | |
| 49 | the user's order commands | last | |

## PM decisions (to copy into DECISIONS.md after integration)

- Instants in the schedule and scheduler APIs are `core.time.Timestamp` (UTC millis), like the
  rest of core; wall-clock reading uses the `tzinfo` the caller passes. Core never imports `zoneinfo`.
- `every N hours` and `every N minutes` count real elapsed time from the anchor, so daylight
  saving does not move them; only `at HH:MM` schedules follow the wall clock.
- The first run of an interval order is one interval after its creation, never at creation.
- `parse_schedule` takes the minimum interval as a keyword (default 15 minutes), so item 48 can
  pass a larger configured value.
- Keywords and day names are case-insensitive, words may be separated by several spaces, and
  the canonical form is lower case with days in Monday-first order; all seven days print as
  `every day` and Monday to Friday as `every weekday`.
- Item 46 starts after item 44 is merged rather than in parallel, so it uses the real
  `Schedule` and `next_run` instead of an agreed stand-in.
