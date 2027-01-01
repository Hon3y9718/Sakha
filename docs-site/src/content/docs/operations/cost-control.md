---
title: "Cost control"
description: "Keep model spending down: your own keys, daily token limits, smaller models and fewer tokens."
---

Sakha itself is free. The cost is what your model provider charges for each call. You bring your own keys, so the charges go to your account, and Sakha has several ways to keep them small and a hard stop if you want one.

## Bring your own key

Sakha has no account of its own and adds no margin. You add a key from the provider with `agentos keys` (or `/keys` in the chat), and it is kept in your keychain. Check your provider's usage page as well: Sakha's figures are its own count. See [Model key](/safety/model-key/).

## Choose a model

The model is a setting, written `provider:name`. Providers Sakha can use are anthropic, gemini, openai, together, groq, deepseek, qwen, deepinfra and ollama. A small model costs less per call and is often enough. Ollama runs a model on your own machine and needs no key.

In the chat:

```text
/model
/model openai:gpt-4.1-mini
```

The default is `openai:gpt-4.1-mini`. Switching sends the conversation so far to the new provider, and asks first if you have not used that provider before. Each provider's prices are on its own site.

## Limit how much one task can use

| Setting | Default | What it limits |
|---|---|---|
| `max_steps` | 20 | Model turns one task may take before it stops |
| `max_output_tokens` | 4096 | The longest reply one call may give |

Lower them to bound a single task. A reply cut off at the output limit ends the task with a note. Change one with `agentos config set`; see [Config and settings](/usage/config-and-settings/).

## Limit how much a day can use

| Setting | Default | What it limits |
|---|---|---|
| `server.daily_token_budget` | 500000 | Tokens the server's tasks use per day |
| `orders.daily_token_budget` | 500000 | Tokens standing orders use per day |
| `server.daily_spend_limit_usd` | not set | A dollar cap per day |

When a budget is reached, no new task starts. A token budget needs no prices. A dollar limit needs them, because Sakha ships no price list and never fetches prices online. If you set `server.daily_spend_limit_usd`, add prices for every model you use to the `[prices]` part of your config file, in dollars per million tokens from your provider's price page:

```text
[prices]
"openai:gpt-4.1-mini" = { input = 1.00, output = 2.00 }
```

Those numbers are only an example of the shape. Use your provider's real figures. With a dollar limit set and no price for the model in use, the call is refused with a message that says so. `agentos doctor` reports missing prices too.

## Watch it

```
agentos monitor
```

The last line shows spend today and this month. A call with no price shows as `cost unknown`, never $0. See [Monitoring](/operations/monitoring/).

## Spend fewer tokens

- Disable or remove skills you do not use: each enabled skill adds its name and description to every request. `skills.catalogue_chars` caps the list, and the chat warns above `skills.warn_above` skills.
- Turn off connectors you are not using with `agentos connectors disable NAME`. Their tools are part of each request.
- Start a fresh conversation with `/clear` when the old one is long.
- Make standing orders less frequent. The smallest gap is 15 minutes, and each run spends tokens.
- Run live evals only on purpose: `agentos eval --live` calls real models and costs money. Plain `agentos eval` uses recorded replies and is free.

:::note[Arrives with v0.0.1]
Dollar limits and price tables are set by hand in the config file today. Setting them from the web page or a phone is planned.
:::

## Next

Continue with [The big picture](/architecture/big-picture/).
