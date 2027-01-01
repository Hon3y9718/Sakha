---
title: "Add a setting"
description: "The files to change and the rules to follow when you add a new setting, so every channel reads it the same way."
---

A setting is one value in `config.toml` that changes how Sakha behaves. Adding one touches three places: the shape of the config, the registry that says who may change it, and the docs. Tests make sure the first two never drift apart. Read [Settings](/reference/settings/) first to see the existing ones, and `docs/design/settings.md` for the tiers.

## The idea: one list, many channels

The terminal, the server API, the web pages and the chat tools all change settings through one service, `SettingsService` in `src/agentos/cli/settingsvc.py`. It takes its rules from one list, `REGISTRY` in `src/agentos/core/settings.py`. So you add the setting once, and every channel follows the same rules. Do not add a second code path that writes `config.toml`. `src/agentos/store/configfile.py` is the only safe writer.

## Pick the tier first

| Tier | Meaning | Examples |
|---|---|---|
| plain | Any paired device may read and change it. Chat changes it only after you approve "change NAME from A to B". | `max_steps`, `server.daily_token_budget` |
| widens | It gives an agent more power (folders, trusted shell rules, domains, connectors). From the web, phone or chat, a change is an approval request showing the exact change. | `files.allowed`, `shell.trusted` |
| secret | A key. Write-only, never returned, logged or sent to a model. | `secrets` |

Some settings are console only (`server.listen`, `mode`): only the file or `agentos config set` may change them. If the setting could let an agent do something new, it is `widens`. When unsure, choose the stricter tier.

## Steps

1. **Write the criterion** in `docs/PLAN.md`, then the tests, and watch them fail. See [Testing](/maintainers/testing/).
2. **Add the field** to the right model in `src/agentos/core/config.py` (for example `ServerConfig`). Use a strict type with limits, `extra="forbid"` is already set, and give it a safe default. Example to copy: `daily_token_budget` in `ServerConfig`, an integer with a minimum and maximum.
3. **Add the registry row.** In `src/agentos/core/settings.py`, add `("section.name", "One line, plain words.")` to `_DESCRIPTIONS`. The description must be one line.
4. **Set its flags.** Put the name in `_WIDENS` if it widens, in `_APPLIES_NOW` if a running server picks up the change at the next task (otherwise it needs a restart), in `_CONSOLE_ONLY` or `_READ_ONLY` if it applies.
5. **Default file text.** `default_config_text` writes every plain setting with its description as a comment, straight from the registry and the config defaults. A list that starts empty goes in `_LISTS`; an optional value with no default needs an example in `_EXAMPLES`.
6. **Use the value** where it matters, reading it from the parsed `Config`. Never read `config.toml` from `core`; the CLI reads the file and passes values in.
7. **Docs.** Update `docs/design/settings.md` if a default or tier is part of a design decision, and mention it in the user docs page for the feature.
8. **Tests.** Add them to `tests/core/test_settings.py` and `tests/cli/test_config_set.py` or the file for the feature.

## What the existing tests already check

`tests/core/test_settings.py` has the guard rails:

- every config field has a registry entry, and every registry entry names a real config field (so you cannot add one side only);
- each description is one line;
- the tiers follow the design;
- each entry says whether it applies now or after a restart;
- only plain, typeable settings can be set through a channel.

Because those tests exist, a half-finished setting fails the suite right away. You still need tests for what your setting does: the boundary values (the limit itself, one above, one below), and that a wrong type is refused with a message that never repeats the value.

## Traps

- A value that reaches logs, the audit log or a terminal must not carry control characters.
- Never put a key or secret value in a setting. Store only the name of the variable that holds it.
- If a setting change is only safe when the file stays valid, go through `replace_config`, which checks the new text and swaps the file in all at once.

## Next

Continue with [Add a CLI command](/maintainers/add-a-cli-command/).
