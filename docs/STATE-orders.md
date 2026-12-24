# State: standing orders (step 3, branch `orders`)

The `orders` PM keeps its notes here until the plan integration PR lands in `cli`. Until then
the plan's own item numbers (44-49, PR #21 `plan-standing-orders`) are used, and PLAN, TODO and
DECISIONS are not edited.

## Items

| Item | What | Status | PR |
|---|---|---|---|
| 44 | schedule language, `core/schedule.py` (SCHED 1-4) | PR open, not merged; fix half done | #44 |

## Paused (2026-12-23, by the user's order: usage budget and machine load)

Nothing is merged into `orders` yet. Do not start, restart, review or merge anything until told.

- PR #44 (`orders-schedule`): reviewed. Full suite passed on it (2194), pyright and ruff clean,
  mutation clean apart from wording and equivalent survivors. One real bug found in review:
  `parse_schedule("once at 9999-12-31 23:59")` then `next_run` in a zone behind UTC (New York)
  raises `OverflowError` (year 1 underflows ahead of UTC), which would crash the scheduler.
- Fix asked for: refuse a `once` year outside 2000 to 2999 ("the year must be 2000 to 2999"),
  bad-text examples 1999 and 3000, `onces` strategy narrowed to that range, and a property test
  that `next_run` never raises for any parsed schedule in any zone including `Etc/GMT-14` and
  `Etc/GMT+12`. The worker was stopped mid-way: the change is UNCOMMITTED in worktree
  `.claude/worktrees/agent-a906dff8bfaf94e45` (branch `orders-schedule`; the year check is in
  `schedule.py`, its mutation run was clean, the full suite and the push were not done).
- On resume: in that worktree check `git status` and `git diff`, confirm the new property test
  fails without the year check, run the full suite, commit ("Limit one-time schedules to years
  that can always be worked out"), push, re-review, squash-merge #44. Then start item 46 with
  the scheduler design under PM decisions below.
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
- A `once` year must be 2000 to 2999: a year near 9999 or 1 made `next_run` overflow in some
  zones (found in review of PR #44), and an order is for the foreseeable future.
- Order ids are plain `UUID` values (no wrapper type around a single value).
- The scheduler counts from the later of the order's creation and its last resume, so times that
  fell while an order was paused are never run or recorded on resume. The interval anchor stays
  the creation time.
- The catch-up window is never shorter than one minute, so a scheduler that wakes a moment late
  never records an on-time run as missed when `catch_up_minutes` is 0.
- `due` also takes the token use of recent order runs (start time, tokens) and sums those that
  started in the last 24 hours, counting any dated after `now` too, so a clock going backwards
  cannot free budget.
- Item 46 starts after item 44 is merged rather than in parallel, so it uses the real
  `Schedule` and `next_run` instead of an agreed stand-in.
