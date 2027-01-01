---
title: "Allowed folders"
description: "Which folders the file tools and the shell may use, how you grant one, and the places that are never allowed."
---

An agent can only read or change files inside folders you have allowed. Everything else is refused, even if the model asks politely. The list of allowed folders is the `files.allowed` setting, plus folders you grant while you chat. With no allowed folder, the file tools have nothing to work in.

## How you allow a folder

1. **In chat.** The first time you start a chat in a folder that is not allowed, Sakha asks "Trust this folder?" and offers four answers: yes always (saved), yes for this session only, read only (saved), or no. A no grants nothing, and every file and shell call is refused until you allow a folder.
2. **Any time, with `/folders`.** In chat, `/folders` lists the folders, `/folders add PATH` allows one for reading and writing, `/folders add PATH --read` allows reading only, and `/folders remove PATH` takes one away.
3. **In the settings file.** Put the path in `files.allowed` in `config.toml`. Saved grants from the first two ways are recorded in the `[grants]` part of the same file, with the time and where they were given from.

:::note[Arrives with v0.0.1]
Sakha will create its own workspace folder at first start and allow reading of Desktop, Documents, Downloads and your media folders by default, and it will ask for a confirmation before opening any other folder. The start question above is replaced by this. A `folders` command for the terminal comes with it.
:::

## What "read" and "write" mean

| Grant | File tools | Shell |
|---|---|---|
| Read only | list, read, find by name, search | only the lowest-risk commands (see [Risk tiers](/safety/risk-tiers/)) |
| Read and write | also write new files; edit and delete ask you first | commands ask you first by their risk |

Writing a new file needs no question. Overwriting, editing and deleting always show you the exact change and wait for your yes. Delete moves the file to the Trash.

## Places that are never allowed

Sakha refuses to grant these, whatever you type:

- the root folder, and your whole home folder (grant a folder inside it);
- Sakha's own data folder ([The data folder](/files/data-folder/));
- your Library folder, and system folders such as `/etc`, `/usr`, `/bin` and `/System`;
- any folder that holds keys or credentials, such as `.ssh`, `.gnupg`, `.aws`, keychain files and Google's config folder;
- a folder that contains one of these protected places.

Inside a folder you did allow, some names are still off limits: `.env` files, `.ssh`, keychain files and `.git/config`. Writing is also refused in `.git` and in places a later program would run from, such as shell startup files and editor settings folders. The code for all of this is `src/agentos/core/grants.py` and `src/agentos/tools/folders.py`.

## How paths are checked

- Paths with `..` are refused.
- Sakha opens each part of a path one at a time and never follows a symbolic link out of the allowed folder, so a link planted in a folder cannot lead elsewhere.
- A file larger than `files.max_read_bytes` is refused (256 KiB by default, 4 MiB at most).
- A project note file called `AGENTOS.md` at the top of an allowed folder is read into the agent's instructions, up to 8 KiB, for the first three allowed folders.

## Next

Continue with [The skills folder](/files/skills-folder/).
