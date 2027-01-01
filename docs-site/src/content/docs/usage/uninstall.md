---
title: "Uninstall"
description: "Remove Sakha, its data and its keychain entries, and keep a copy of the audit log if you want."
---

`agentos uninstall` removes Sakha from your computer. It first lists everything it will remove, with sizes, and then asks you to type a word before it deletes anything. Only you can run it: no tool, chat, MCP or API path can.

## Run it

```
agentos uninstall
```

It lists:

- The data folder (`~/.agentos/` by default): config, the database with the audit log and task records, skills and history.
- The folder where outside tool servers keep their state.
- The keychain entries it can name, such as model keys and Google tokens.
- A running server, which it stops first.
- The `uv tool` install of the program, when that is how it was installed. For other installs it prints the matching remove command for you to run.

Then it waits for you to type the word `uninstall`. Nothing is removed before that. If a step fails, it stops at that step and says which.

## Keep a copy of the audit log

The audit log records what every agent did. If you want to keep it, ask for a copy before deletion:

```
agentos uninstall --keep-audit audit-copy.db
```

The copy is a private file (readable only by you).

## For scripts

```
agentos uninstall --yes
```

`--yes` skips the typed word but still lists what it removes.

## What it does not touch

- The git clone of Sakha and its `.venv`, if you installed from a clone. They are yours.
- Any `.env` file. If one sits inside the data folder, it is left in place and reported.
- Anything outside Sakha's own folders. It refuses to run on `/`, on your whole home folder, or on a folder not named like Sakha's.
- Google's side of a sign-in. Before you uninstall, run `agentos disconnect google` to end the sign-in at Google and delete its secrets, or remove access in your Google account settings afterwards.

## Order

Stop the server, remove the data, remove the keychain entries, and only then remove the program.

:::note[Arrives with v0.0.1]
After the rename, the command will be `sakha uninstall`.
:::

## Next

Continue with [Connect Claude Code](/recipes/connect-claude-code/).
