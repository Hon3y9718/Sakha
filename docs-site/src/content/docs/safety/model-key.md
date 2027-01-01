---
title: "The model key"
description: "Where Sakha looks for your model key, where it is stored, and how it is kept out of logs and prompts."
---

Sakha does not include a model. You bring your own account with a model provider and give Sakha the key (a long secret password for that account). This page explains where the key lives, the order Sakha looks in, and what protects it. You never need to put the key in a settings file, and Sakha rejects one that looks like a key.

## The name of the key

Each provider has a fixed name for its key: the provider name in capitals plus `_API_KEY`. For example `OPENAI_API_KEY`, `GEMINI_API_KEY` and `TOGETHER_API_KEY`. The providers are Anthropic, Gemini, OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra and Ollama. Ollama runs on your own machine and needs no key.

If you want a different name, the `[secrets]` table in the settings file maps a provider to an environment variable name. It holds the name, never the key itself.

## Where Sakha looks

It checks these in order and uses the first it finds:

1. A key you typed during this run.
2. The environment variable with the key's name.
3. A `.env` file in the current folder, but only in development mode. It is skipped in normal use. If the file can be read by other users, Sakha warns you to run `chmod 600` on it.
4. The keychain of your computer (the macOS Keychain).

## Where to put it

| Where you run Sakha | Put the key in |
|---|---|
| A Mac | Run `agentos keys`. You paste the key (hidden) and it is saved in the keychain, then read back to check. |
| A Linux server | A file only root can read, for example one line `OPENAI_API_KEY=...`, with mode 600, passed to the service by systemd. The VPS guide shows this. |
| Any machine, for one run | Export the variable in your terminal for that session. |

Never paste a key into a chat with the model, a command line that is logged, or a bug report.

## What protects it

- **It is wrapped.** Inside Sakha the key is a secret object that prints as hidden. Tests check it never shows its value (`tests/core/test_secrets.py`).
- **It is filtered.** Text going to the model, the logs, the audit log and approval screens has the key replaced by `[REDACTED]`, including when a reply arrives in pieces.
- **Shell commands cannot see it.** The shell runs with a cleaned environment that holds no keys or tokens, and the sandbox hides the home folder and the data folder.
- **The file tools and the shell cannot read the data folder.** See `tests/tools/test_agentos_home_refused.py`.
- **It is sent only to the provider.** Each adapter has a fixed address and never follows a redirect, so a key is not re-sent elsewhere.
- **Listing is safe.** `agentos config show` shows settings, not keys, and the settings tool refuses anything that names a key.

## If a key leaks

1. Revoke it at the provider first.
2. Make a new one and store it as above.
3. Restart the server if you run one.
4. Check the provider's usage page for spend you did not make.

## Next

Continue with [Code map](/maintainers/code-map/).
