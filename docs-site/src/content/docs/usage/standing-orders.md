---
title: "Standing orders"
description: "Schedule a task to repeat, and pause, resume or delete it later."
---

A standing order is a task you ask Sakha to repeat on a schedule, such as "every weekday at 09:00, summarise my notes". You create it, and only you can change it: no tool the model is offered can add, pause or delete an order. An order run uses the same agent and the same permission gate as a task you type, so risky steps still need your approval.

Orders run while the terminal chat is open. If the chat is closed when a time comes, the run is late or skipped (see below).

## Create one

```
agentos orders add morning-notes "every weekday at 09:00" "summarise my notes"
```

Sakha shows the schedule, the text and when it will next run, and asks before saving. The same works inside the chat with `/orders add`.

## Schedule words

| You write | Meaning |
|---|---|
| `once at 2027-03-01 09:30` | One time only |
| `every day at 08:00` | Each day |
| `every weekday at 09:00` | Monday to Friday |
| `every monday, friday at 17:30` | The days you list |
| `every 2 hours` or `every 30 minutes` | A fixed gap of real time |

Times use this computer's time zone. Hours are 0 to 23. A repeating gap cannot be shorter than `orders.min_interval_minutes` (15 by default).

## Look after your orders

```
agentos orders list
agentos orders pause morning-notes
agentos orders pause --all
agentos orders resume morning-notes
agentos orders delete morning-notes
```

`agentos orders list` shows each order and its next runs. Adding, pausing, resuming and deleting are each written to the audit log first. In the chat, `/orders stop` pauses every order and cancels runs in progress.

## When things go wrong

- Three failures in a row pause the order automatically, and the pause is audited.
- A run missed while Sakha was off may still start if it is within `orders.catch_up_minutes` (60 by default). Otherwise it is skipped and recorded as skipped.
- No more than `orders.max_parallel` orders run at once (2 by default).
- Orders share a token budget of `orders.daily_token_budget` per day (500000 by default).
- An order waits `orders.approval_wait_minutes` (60 by default) for an approval, then gives up.

To stop every order at once, run `agentos orders pause --all`. The setting `orders.enabled` is not changed with `agentos config set`; orders are paused and resumed with `agentos orders`. See [Config and settings](/usage/config-and-settings/).

## Try it

The recipe [Write a standing order](/recipes/write-a-standing-order/) goes step by step. For the design, read [Scheduler](/architecture/scheduler/).

## Next

Continue with [Connectors](/usage/connectors/).
