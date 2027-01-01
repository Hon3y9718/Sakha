---
title: "First run"
description: "What setup asks, where the model key is kept, and how to check that everything is ready."
---

The first time you use Sakha you pick a model provider and give it your API key. This page shows what the setup asks, where the key ends up, and how to change either later. The key is never shown, logged or put in a settings file.

## Run setup

```
agentos setup
```

The wizard welcomes you with three steps: pick a provider, paste its key (hidden as you type), done. The default provider is OpenAI with the model `gpt-4.1-mini`. Others you can choose are Anthropic, Google Gemini, Together AI, Groq, DeepSeek, Qwen, DeepInfra and Ollama (which needs no key). The wizard also covers the folders Sakha may use and a check of the shell sandbox. Anything that saves a key or changes settings asks first.

To only check without changing anything:

```
agentos setup --check
```

## Where the key lives

Sakha looks for a key in this order:

1. The environment variable for the provider.
2. A `.env` file, in development mode only.
3. The system keychain.

Saving goes to the keychain. On a server with no keychain, put the key in an environment file that your service loads, such as `/etc/agentos/keys.env` (see [Install on a VPS](/get-started/install-vps/)). You can add or replace a key any time on a Mac:

```
agentos keys
```

Keys are never stored in `config.toml`. A file with something that looks like a key is rejected. See [Model key](/safety/model-key/).

## Where settings live

The settings file is `config.toml` in the data folder, which is `~/.agentos` unless the `AGENTOS_HOME` variable names another. With no file, Sakha starts on defaults and writes nothing. Settings you may want first are `model`, `files.allowed` and `shell.enabled`. List them with `agentos config show` and change one with `agentos config set`. See [Config and settings](/usage/config-and-settings/).

## Check it

```
agentos doctor
```

It prints `problem:` lines, each with a fix, or says "no problems found". Then try:

```
agentos run "say hello"
```

If the key is missing, the error names the variable and tells you to run `agentos keys`.

## Next

Continue with [Connect a client](/get-started/connect-a-client/).
