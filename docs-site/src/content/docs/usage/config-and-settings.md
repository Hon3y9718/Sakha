---
title: "Config and settings"
description: "Read and change Sakha's settings file, and learn which settings only you can change by hand."
---

Sakha keeps its settings in one plain file, `config.toml`, in its data folder (`~/.agentos/` by default, or the folder named by the `AGENTOS_HOME` variable). It holds settings only, never secrets: keys are stored in your keychain. If the file is missing, Sakha starts on its defaults and writes nothing. A typo or unknown name is an error, so a safety setting cannot silently turn off.

The full list of settings, with defaults, is the generated [Settings reference](/reference/settings/). This page explains how to work with them and why some are guarded.

## Commands

```
agentos config show
agentos config path
agentos config validate
agentos config diff
```

| Command | What it does |
|---|---|
| `agentos config show` | Lists every setting with its source (default or your file) |
| `agentos config path` | Prints where the file is |
| `agentos config validate` | Checks the file line by line |
| `agentos config diff` | Lists only what differs from the defaults |

To change or reset one plain setting:

```
agentos config set max_steps 30
agentos config reset max_steps
```

The value is checked before anything is written. A bad value is refused and the file is left alone. Sakha keeps your comments in the file and records each change in the audit log (without secret values).

## Three kinds of setting

Every setting is in a registry that says who may change it. That is why the table is not copied here.

1. **Plain.** For example the model, the step limit, output length, daily token budgets, timeouts and the server port. You can change these with `agentos config set`, and a chat tool may change one only after you approve "change NAME from A to B".
2. **Widening.** These let Sakha do more: allowed folders, trusted shell commands, allowed domains, skill folders, connectors, the shell switch and the list of tools that always ask. They are never changed silently. In the chat, a change is a question that shows the exact change. `agentos config set` refuses most of them and says how to change each one.
3. **Secret.** API keys. Write-only: you enter them in a hidden prompt with `agentos keys` (or `/keys`), they live in the keychain, and they are never shown, logged or sent to a model.

Two settings are console-only. `server.listen` (which address the server listens on) and `mode` can be changed only by editing the file on the machine itself, not from a device.

## Now or after a restart

Each setting says whether it applies to the next task or needs a restart. The model, the step limit, output length, token budgets and order limits apply at once. The server's port and listen address, and the shell and folder settings, need:

```
agentos stop
agentos serve
```

## Try it

```
agentos config diff
agentos config set max_output_tokens 2048
agentos config show
```

`max_output_tokens` is one reply's length; a larger number allows longer replies and can cost more. See [Cost control](/operations/cost-control/).

:::note[Arrives with v0.0.1]
Changing plain settings from the web page or a phone is planned. Today, use the commands above on the machine, or edit the file.
:::

## Next

Continue with [Skills](/usage/skills/).
