---
title: "Privacy and data"
description: "What stays on your machine, what is sent to your model provider and to Google, and how secrets are filtered."
---

Sakha keeps its records on your own machine or your own server. It has no Sakha cloud and sends nothing to the project. Data leaves only for two reasons: the text of your conversation goes to the model provider you chose, and tool servers you connect (such as Google's) receive the calls you or the model make to them. This page lists each case.

## What stays on your machine

Everything in the data folder (`~/.agentos` by default, or the folder named in `AGENTOS_HOME`) is local:

- the settings file `config.toml`
- the database `agentos.db`, which holds the audit log, task records and logs
- the paired-device list, which keeps only a hash of each device token

The folder and its files are created private to your user, and Sakha warns if others can read them. See [The data folder](/files/data-folder/).

The audit log records who did what, when and the result. It only adds rows. The database refuses edits and deletes. It lives on your disk and is never uploaded. `agentos debug export` writes a zip for your own use and never uploads it.

## What goes to your model provider

When a task runs, Sakha sends the provider you picked (for example OpenAI, Google Gemini or a provider on your own machine such as Ollama):

- your messages and the conversation so far
- the system prompt and the tool descriptions
- the results of tools the model called, such as file contents it read or command output

That is text only. The model never receives audio, images of your screen or your key. You choose the provider with the `model` setting and bring your own key. The provider's own privacy terms apply to what it receives. If you want no data to leave, use a provider that runs on your own machine.

Sakha's own network calls use fixed addresses per provider. Redirects are never followed, so a key cannot be re-sent to another host.

## Redaction

Every key Sakha knows about is replaced by `[REDACTED]` in text that goes to the model, to logs, to the audit log and to an approval screen. This includes text that arrives in pieces while a reply streams. A key you paste into a chat as plain words that Sakha does not know about cannot be recognised, so keep keys out of chats. See [The model key](/safety/model-key/).

## Voice

Voice is planned, not built. The design says speech is turned into text on your phone or computer, and only the text reaches the model. The wake word runs on the device, and no audio leaves before it fires or you press push-to-talk.

## Google (Gmail, Drive, Calendar)

Google data is reached only through Google's own tool servers, never through Google's REST interfaces. The calls go to Google's hosts for sign-in (`accounts.google.com`, `oauth2.googleapis.com`) and Google's three tool-server hosts. What Google returns becomes part of the conversation, so it goes to your model provider like any other tool result.

- Sakha creates Gmail drafts. It does not send mail.
- Writes always ask first, and a tool Sakha does not know is treated as a write.
- Anything stored that is derived from Google data (summaries, caches, notes) carries a source tag and expires after 30 days (`src/agentos/core/derived.py`). Raw Google content is not stored unless a feature needs it.
- `agentos disconnect google` ends the sign-in at Google and deletes its secrets here.

## Other connected servers

A tool server you add by hand receives the calls made to it, and nothing else. Its secrets go in the secret store, never in config text, and a secret it echoes back is filtered. Add only servers you trust. See [Threat model](/safety/threat-model/).

## Removing everything

`agentos uninstall` lists, then deletes, all Sakha data, keychain entries and the installed tool. `--keep-audit PATH` saves a copy of the audit log first.

## Next

Continue with [Threat model](/safety/threat-model/).
