---
title: "Quickstart"
description: "Five steps on one computer, from install to a first answer and a first approval."
---

This takes about five minutes and uses one computer. You install Sakha, give it a model key, and ask it something. Nothing leaves your machine except calls to the model provider you choose.

## Before you start

- A Mac or Linux machine (arm64 or x86_64). The install script sets up `uv` and Python for you.
- An API key from a model provider. The default model is `openai:gpt-4.1-mini`, so an OpenAI key is the easiest start. Other providers work too; see [First run](/get-started/first-run/).

## 1. Install

The install script reads from the release page:

```
curl -fsSL https://github.com/Sakha-AI/Sakha/releases/download/v0.0.1/install.sh | sh
```

Release v0.0.1 is not published yet. Until it is, install from a checkout of the code with `uv sync`, then run every command below as `uv run agentos`. [Install on a Mac](/get-started/install-mac/) lists every route and what exists today.

## 2. Check it

```
agentos --version
agentos doctor
```

`doctor` lists what is missing and which command fixes each problem. It changes nothing.

## 3. Set up

```
agentos setup
```

This asks you to pick a provider and paste its key. The key is hidden as you type and is stored in your keychain, never in the settings file.

## 4. Ask one question

```
agentos run "list the files in my allowed folders"
```

The reply prints to the terminal. For a conversation, run `agentos` on its own to open the chat.

## 5. See an approval

Ask for something that changes things, such as writing a file. The chat stops and shows the exact action. Nothing happens until you answer. This is the main safety rule: risky actions always wait for you. The page [Approvals](/usage/approvals/) explains the dialog.

## Where it went

Everything Sakha keeps (settings, audit log, task records) is in one folder, `~/.agentos`. See [Data folder](/files/data-folder/). To see what Sakha did, run `agentos tasks`, then `agentos audit` with a task id from that list.

## Next

Continue with [What Sakha is not](/start-here/what-sakha-is-not/).
