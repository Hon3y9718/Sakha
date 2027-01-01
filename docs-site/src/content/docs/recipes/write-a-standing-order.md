---
title: "Write a standing order"
description: "Schedule a repeating task, check when it will run, and stop it if you change your mind."
---

This recipe makes a standing order that writes a short summary every weekday morning. A standing order is a task that repeats on a schedule. You create it, and only you can change it. Risky steps inside it still ask for your approval. Read [Standing orders](/usage/standing-orders/) for the background.

Orders run while the terminal chat is open, so this recipe ends with leaving the chat running.

## 1. Choose a name, a schedule and the text

- Name: a short word, for example `morning-notes`.
- Schedule: `every weekday at 09:00`. Other forms: `once at 2027-03-01 09:30`, `every day at 08:00`, `every monday, friday at 17:30`, `every 2 hours`. The smallest repeating gap is 15 minutes.
- Text: what you would type to the agent, for example `summarise my notes`. Write it so it works with nobody watching. Ask for a result, not a chat.

## 2. Add it

```
agentos orders add morning-notes "every weekday at 09:00" "summarise my notes"
```

Put the schedule and the text in quotes, because each is one argument. Sakha shows the schedule, the text and the next run times, and asks before saving. Answer yes.

## 3. Check it

```
agentos orders list
```

You should see `morning-notes` with its schedule. Times use this computer's time zone. If Sakha cannot find the zone, it uses UTC and says so.

## 4. Let it run

Open the chat with `agentos` and leave it open. At 09:00 the order starts as its own task, with no conversation history, using the same agent and gate as anything you type. You can see the run with:

```
agentos tasks --limit 5
```

If the order wants to do something risky, it waits for your answer for `orders.approval_wait_minutes` (60 by default) and then gives up. Waiting is never yes.

## 5. Pause, resume or delete

```
agentos orders pause morning-notes
agentos orders resume morning-notes
agentos orders delete morning-notes
agentos orders pause --all
```

Three failures in a row pause an order on their own. Each change is written to the audit log.

## Tips

- Test the text with `agentos run "summarise my notes"` first.
- A run missed while Sakha was closed starts late only if it is within `orders.catch_up_minutes` (60 by default); otherwise it is skipped.
- Orders share a daily token budget, `orders.daily_token_budget`. See [Cost control](/operations/cost-control/).

## Next

Continue with [Pair a phone](/recipes/pair-a-phone/).
