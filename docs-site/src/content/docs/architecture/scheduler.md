---
title: "The scheduler"
description: "How standing orders are stored, when a run is due, and why the decision is separate from the waking loop."
---

A standing order is a task you asked for in advance, on a schedule, such as "every weekday at 08:00, summarise my calendar". The scheduler is what starts those tasks at the right time. It splits into a pure function that decides and a small loop that acts, so the timing rules can be tested without a clock or a database.

## The split

<svg role="img" viewBox="0 0 702 52" width="100%" style="max-width:702px" xmlns="http://www.w3.org/2000/svg">
<title>Scheduler split</title>
<defs><marker id="sc" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="63.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Wake</text>
<text x="63.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">loop</text>
<line x1="122" y1="26.0" x2="146" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#sc)"/>
<rect x="148" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="207.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">due(): pure</text>
<text x="207.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">decision</text>
<line x1="266" y1="26.0" x2="290" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#sc)"/>
<rect x="292" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="351.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Start or</text>
<text x="351.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Skip</text>
<line x1="410" y1="26.0" x2="434" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#sc)"/>
<rect x="436" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="495.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Task runs</text>
<text x="495.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">through gate</text>
<line x1="554" y1="26.0" x2="578" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#sc)"/>
<rect x="580" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="639.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Audit</text>
<text x="639.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">and state</text>
</svg>

## The pieces

| Part | File | Job |
|---|---|---|
| The schedule language | `src/agentos/core/schedule.py` | Parses the text into `Once`, `Weekly` or `Interval` and finds the next run. |
| The order types | `src/agentos/core/orders.py` | `StandingOrder`, `OrderState` and the `OrderStore` protocol. |
| The decision | `src/agentos/core/scheduler.py` | `due(...)` returns what to start, what to skip and which orders to pause. It is pure. |
| The storage | `src/agentos/store/orders.py` | The `orders` and `order_runs` tables in `agentos.db`. |
| The loop | `src/agentos/cli/scheduler.py` | `OrderScheduler` sleeps until the next due time, asks `due`, starts each run and audits it. |
| The commands | `src/agentos/cli/orders.py` | `agentos orders` list, add, pause, resume and delete. |

## Schedule text

`parse_schedule` accepts `once at YYYY-MM-DD HH:MM`, `every <days> at HH:MM` (`day`, `weekday`, or day names such as `monday, friday`) and `every N minutes` or `every N hours`. Times are in the time zone of the machine that added the order. The shortest interval is `orders.min_interval_minutes`, 15 by default.

## What `due` decides

For each enabled order it lists the scheduled times since the last handled one, up to now. Only the newest can start. Older ones are skipped as missed. The newest then meets the limits and ends as a `Start` or a `Skip` with a reason:

| Reason | When |
|---|---|
| missed | The time is older than `orders.catch_up_minutes` (default 60), or a newer time exists. Late runs are dropped, never stacked up. |
| still running | The previous run of this order has not finished. |
| budget | `orders.daily_token_budget` is used up for the last 24 hours. |
| too many runs | `orders.max_parallel` (default 2) runs are going. |

An order that has failed three times (`FAILURES_BEFORE_PAUSE`) is paused automatically, and the pause is audited.

## Why it is built this way

- **Decide, then act.** `due` returns data and touches nothing, so property tests can throw random clocks, schedules and limits at it. The loop only wakes, calls it and records what came back.
- **Each run is a task like any other.** `OrderScheduler` starts it through the same runtime, agent, gate and approver as a typed command, with no conversation history. Its origin is the order (`FromOrder`), so the audit log says which order started it (invariant 1).
- **Orders do not bypass approval.** A risky step in a run still needs your yes, within `orders.approval_wait_minutes` (default 60). If nobody answers, it is denied. The scheduler cannot approve anything.
- **Only you change an order.** The scheduler and the model have no tool to add or edit orders. `agentos orders` writes the audit event first and changes nothing if that write fails.
- **Bounded waking.** The loop naps at most 60 seconds at a time, so a new order or a changed system clock is noticed.

## Where it runs today

The scheduler runs inside the terminal chat while it is open (`src/agentos/cli/app.py` creates it). The headless server process does not start it yet, so an order only fires while a chat is running, for example on a machine left open in a terminal multiplexer. The setting `orders.enabled` turns the whole thing off. See [Nightly standing order](/workflows/nightly-standing-order/).

## Next

Continue with [System tour](/architecture/system-tour/).
