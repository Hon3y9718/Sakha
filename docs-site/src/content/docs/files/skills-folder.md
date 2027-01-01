---
title: "The skills folder"
description: "Where installed skills and drafts are kept, what a skill folder must contain, and how Sakha decides which skills it offers."
---

A skill is a folder with a file called `SKILL.md`. It teaches Sakha one routine in plain text, with no code needed. Installed skills live in the `skills` folder inside the data folder, and each skill has one folder named after it. This page explains what is on disk. To use skills, read [Skills](/usage/skills/); to write one, read [Write a skill](/recipes/write-a-skill/).

## Where skills come from

| Place | What it is | Code |
|---|---|---|
| `~/.agentos/skills/<name>/` | Skills you installed. Private permissions. | `src/agentos/skills/library.py` |
| Folders in `skills.folders` | Extra folders of your own that Sakha also searches. | `src/agentos/skills/library.py` |
| `~/.agentos/skill-drafts/<name>/` | Drafts the agent proposed. Not active until you review them. | `src/agentos/skills/drafts.py` |
| The skills lock file, skills.lock | A record of each installed skill: its name, where it came from, the exact commit for a git source, a hash of its files, whether it is enabled, and when it was installed. | `src/agentos/skills/lock.py` |

If two places hold a skill with the same name, the first found wins and the other is marked hidden.

## What a skill folder holds

```text
report/
  SKILL.md        required: a header between --- lines, then the instructions
  template.md     optional supporting files the skill may ask for
```

The header needs a `name` that matches the folder name and a `description`. A name is lowercase letters, digits and single hyphens, at most 64 characters. The description is capped at 1024 characters. Other header fields are optional, for example an argument hint, a list of tools the skill says it uses, and switches that keep a skill for you only or for the agent only. The reader is `src/agentos/skills/skill.py`.

Limits that are checked before a skill is kept: at most 100 files, no symbolic links, no path that leaves the folder, a download of at most 5 MiB, and a draft of at most 64 KiB. At most 20 drafts can wait at once.

## The four states

| State | Meaning |
|---|---|
| Enabled | On disk, reviewed by you, offered to the agent. |
| Disabled | On disk, never offered. Costs nothing. |
| Needs review | A file changed after you approved it, or it has no approval yet. It stays off until you review it again. |
| Hidden | Another skill with the same name came first. |

Every request carries a short list of enabled skills (name and description), so a long list costs tokens. The settings `skills.catalogue_chars`, `skills.description_chars` and `skills.warn_above` cap and warn about that. `skills.only` limits the offer to the names you list.

## Why the hash matters

When you install a skill, Sakha shows you its files and records their hash. Each time the skill loads, the files are hashed again. If anything changed, the skill turns to "needs review" and is not used until you approve it. That way a skill cannot change under you after you trusted it. A skill still cannot approve anything or widen what the agent may do: every action it asks for goes through the normal permission gate.

## Managing them

In chat, `/skills` lists them, and `/skills install SOURCE`, `enable`, `disable`, `update`, `review` and `remove` manage them. Install, update and removal are written to the audit log as your actions. See [Skills](/usage/skills/) for the full walk through, and [The data folder](/files/data-folder/) for the rest of what lives beside them.

## Next

Continue with [Repository layout](/files/repository-layout/).
