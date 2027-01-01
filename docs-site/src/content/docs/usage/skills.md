---
title: "Skills"
description: "Install, run and manage skills, the text files that teach Sakha a job you repeat."
---

A skill is a folder with one file, `SKILL.md`. It holds instructions for a routine you repeat, such as "write the weekly report". You can run a skill yourself, and the agent can load one on its own when your request matches. The format is the open Agent Skills format, so an existing skill can be reused unchanged.

A skill is only text the model follows. It never widens permissions and it cannot approve anything: every action it leads to still asks you as usual.

## Run a skill

In the chat, type a slash, the skill's name and your request:

```text
/weekly-report the week of 3 March
```

Your words replace `$ARGUMENTS` in the skill. If the skill has no such placeholder, they are added at the end as `ARGUMENTS: ...`. The transcript shows a collapsed "skill" block you can open to see exactly what was sent. A built-in command such as `/status` always wins over a skill with the same name.

## Install one

In the chat:

```text
/skills install <folder or .zip>
```

You can also give a GitHub, GitLab or other `https` address of a `.zip`, or a `.git` address. A review screen shows every file, its hash and the whole text. The default answer is No. Installing from the web names each host first and asks. The install is pinned to an exact commit or content hash, and nothing updates by itself.

## Manage them

| Command | What it does |
|---|---|
| `/skills` | Lists installed skills |
| `/skills enable NAME`, `/skills disable NAME` | Turns a skill on or off |
| `/skills update NAME` | Fetches a newer copy, with a new review |
| `/skills review NAME` | Approves a skill that changed or was never reviewed |
| `/skills remove NAME` | Removes it (the folder goes to the Trash) |
| `/skills use a b` | For this session, offer only those skills |
| `/skills reset` | Ends that limit |
| `/skills drafts` | Lists drafts the agent has proposed |

If a skill's files change after you reviewed them, it is marked "needs review" and is not offered until you review it again.

## Where skills live

Installed skills are in the `skills` folder inside Sakha's data folder. The setting `skills.folders` can add other folders to search. Sakha never reads a skill from a project folder automatically. See [The skills folder](/files/skills-folder/).

## Skills cost tokens

Every enabled skill adds its name and description to each request. Three settings limit that: `skills.catalogue_chars` (the whole list), `skills.description_chars` (one line) and `skills.warn_above` (the chat warns when more than this many are on, 10 by default). `skills.only` keeps only the names you list. Disable or remove the ones you do not use. See [Cost control](/operations/cost-control/).

## The agent can suggest skills

The agent can load an enabled skill by itself. It can also propose a draft from something you keep repeating, but it can only propose: you open it with `/skills drafts NAME`, read it and decide. A draft you do not want is discarded with `/skills drafts remove NAME`.

Installs, updates, removals and downloads are written to the audit log.

To write your own, follow [Write a skill](/recipes/write-a-skill/).

## Next

Continue with [Debug and doctor](/usage/debug-and-doctor/).
