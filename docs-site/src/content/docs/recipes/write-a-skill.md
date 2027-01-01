---
title: "Write a skill"
description: "Make a small skill by hand, install it and run it, step by step."
---

This recipe makes a skill called `weekly-report`, installs it from a folder and runs it. A skill is a folder with one file, `SKILL.md`: a header between two `---` lines, then the instructions in plain text. It takes about five minutes.

## 1. Make the folder

The folder name must be the skill's name. A name is 1 to 64 lowercase letters, digits and single hyphens.

```
mkdir weekly-report
```

## 2. Write `SKILL.md`

Put this in `weekly-report/SKILL.md`:

```text
---
name: weekly-report
description: Write my weekly report from my notes folder.
argument-hint: the week, for example "3 March"
---
Read the notes from the week named below. Write a short report with three parts:
what I finished, what is blocked, and what is next. Keep it under 200 words.

Week: $ARGUMENTS
```

The header fields that matter:

| Field | Meaning |
|---|---|
| `name` | Must be the same as the folder name |
| `description` | One to 1024 characters. The agent reads it to decide when the skill fits |
| `argument-hint` | Shown in the `/` menu to remind you what to type |
| `disable-model-invocation` | `true` keeps the agent from loading it on its own |

`$ARGUMENTS` is replaced by whatever you type after the skill's name. Write the description for a reader who has not seen the skill: it is also how the agent chooses it.

## 3. Install it

Open the chat with `agentos` and run:

```text
/skills install weekly-report
```

Use the path to the folder if you are not in its parent. A review screen lists every file, its hash and the whole text. Read it. The default answer is No, so answer yes only when you are happy.

## 4. Run it

```text
/weekly-report 3 March
```

If the skill asks the agent to read or write files or run commands, those steps ask you first, exactly as for any task.

## 5. Improve it

Edit the file, then run `/skills review weekly-report` to approve the changed text. Until you do, the skill is marked "needs review" and is not offered. `/skills disable weekly-report` turns it off, and `/skills remove weekly-report` deletes it.

## Tips

- Keep skills short. Every enabled skill adds tokens to each request.
- Do not put secrets in a skill. It is text the model sees.
- A skill cannot approve anything, so do not try to write "approve this" into it.

More in [Skills](/usage/skills/).

## Next

Continue with [Write a standing order](/recipes/write-a-standing-order/).
