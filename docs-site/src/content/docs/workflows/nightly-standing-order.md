---
title: "Nightly standing order"
description: "Add a task that runs by itself on a schedule, check when it will run, and pause or remove it."
---

A standing order is a task you give once and Sakha runs on a schedule, such as every night at 22:00. It still follows every rule: it runs only because you made it, and any risky step still waits for your yes. This page adds one, checks it, and shows how to pause and remove it.

## The steps

<svg role="img" viewBox="0 0 702 52" width="100%" style="max-width:702px" xmlns="http://www.w3.org/2000/svg">
<title>Standing order steps</title>
<defs><marker id="ns" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="63.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">orders add</text>
<text x="63.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">NAME SCHEDULE TEXT</text>
<line x1="122" y1="26.0" x2="146" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ns)"/>
<rect x="148" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="207.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">You confirm</text>
<text x="207.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Add this order?</text>
<line x1="266" y1="26.0" x2="290" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ns)"/>
<rect x="292" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="351.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Chat open</text>
<text x="351.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">at the time</text>
<line x1="410" y1="26.0" x2="434" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ns)"/>
<rect x="436" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="495.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Run as</text>
<text x="495.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">a task</text>
<line x1="554" y1="26.0" x2="578" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ns)"/>
<rect x="580" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="639.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Check with</text>
<text x="639.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">tasks and audit</text>
</svg>

1. **Decide the text and the time.** Write the task as you would type it, and a schedule in one of these shapes: `once at 2027-03-01 09:30`, `every day at 22:00`, `every weekday at 08:00`, `every monday, friday at 18:30`, or `every 2 hours`. The shortest repeat is 15 minutes.
2. **Add it.**

   ```
   agentos orders add nightly-notes "every day at 22:00" "summarise the notes I changed today"
   ```

   It shows the name, the schedule, the time zone (this machine's zone, or UTC with a note if it cannot be found), the next three run times and the text, then asks "Add this order?". Nothing is saved until you say yes.
3. **Check it.**

   ```
   agentos orders list
   ```

   Each line shows the name, schedule, zone, whether it is active or paused, the next run and the last result.
4. **Keep a chat open.** Orders run inside the terminal chat. Start `agentos` in a terminal that stays open, for example inside a terminal multiplexer on a machine that is always on. The headless server does not run orders today. If no chat is open at the scheduled time, the run is skipped as missed once it is more than `orders.catch_up_minutes` (60 by default) late.
5. **Approve anything risky.** If the order reaches a risky step, the dialog appears in that chat and waits `orders.approval_wait_minutes` (60 by default). If nobody answers, the step is denied and the run carries on without it or fails.
6. **See what it did.** `agentos tasks` lists its runs, and `agentos audit TASK_ID` shows each step. The audit start event carries the order name.

## Pause, resume, delete

```
agentos orders pause nightly-notes
agentos orders resume nightly-notes
agentos orders pause --all
agentos orders delete nightly-notes
```

Deleting asks first, and keeps past tasks and audit records. The chat also understands `/orders` with the same words.

## Safety limits

- An order is paused by itself after three failures.
- `orders.max_parallel` limits runs at once (2), and `orders.daily_token_budget` limits tokens used per day (500000).
- Set `orders.enabled` to false in the settings to turn every order off.
- Only you can add, change or remove an order. The agent has no tool for it.

For how the timing decision works, see [The scheduler](/architecture/scheduler/).

## Next

Continue with [Pair a device](/workflows/pair-device/).
