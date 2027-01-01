---
title: "Risk tiers"
description: "How the permission gate and the shell risk reader sort every action into run, ask or refuse."
---

Before any tool runs, a part of Sakha called the permission gate looks at the exact call and decides one of three things: run it, ask you first, or refuse it without asking. Shell commands get an extra step, because a shell line can hide almost anything. A small strict reader sorts each line into a risk tier from 0 (read-only) to 4 (forbidden). This page lists what lands where. Anything the gate does not understand is treated as risky.

## The gate's four answers

The gate lives in `src/agentos/core/gate.py`.

| Answer | What happens | Example |
|---|---|---|
| Allow | Runs with no question | Reading a file inside an allowed folder |
| Needs approval | Stops and shows you the exact action | Overwriting a file |
| Needs a grant | Asks whether the folder may be used, once or for good | A path outside every allowed folder |
| Reject | Refused, you are not asked | An unknown tool name, a forbidden shell line |

The gate checks in this order:

1. Is the tool registered? If not, reject.
2. Does it come from an outside tool server that you have not trusted (`policy.trusted_external`)? Then it asks, and the server's own claim that it is "read only" is ignored.
3. Does it name a folder outside every grant? Then it needs a grant.
4. Ask the tool about this exact call. A tool can say safe, risky or refused. If the check itself fails, the gate asks.
5. Is the tool listed in `policy.always_risky`? Then it asks even if it said safe.

## What asks, by tool

| Action | Result |
|---|---|
| Read, list, search, glob in allowed folders | Runs |
| Create a new file | Runs |
| Overwrite or edit an existing file | Asks |
| Delete a file | Asks (it moves to a trash folder) |
| Change a setting, widen what Sakha may do, stop the server | Asks |
| Revoke a paired device | Asks |
| Change a setting from a standing order, a sub-agent or a client program | Refused |
| A tool from an outside server you have not trusted | Asks |
| A delete-style tool from an outside server | Not offered to the model at all |

## Shell risk tiers

The shell tool runs every command inside the sandbox first, then the reader in `src/agentos/core/shellrisk.py` decides whether to ask. A line made of several commands takes the riskiest part.

| Tier | Meaning | Examples | Asks? |
|---|---|---|---|
| 0 | Read only | `ls`, `cat`, `grep`, `git status`, `git log` | No |
| 1 | Changes files or runs project code, or unknown | `pytest`, `git add`, any command not in the table | Yes, and you may trust that exact rule |
| 2 | Uses the network | `curl`, `wget`, `ssh`, `scp` | Always, never trusted |
| 3 | Destructive or system | `rm`, `chmod`, `kill`, `sudo`, `git push` | Always, never trusted |
| 4 | Forbidden | `curl` piped into a shell, `rm -r` of `/` or your home, `dd` to a disk, `shutdown`, `reboot` | Refused, no question |
| unclear | The reader cannot be sure | `eval`, `sh -c`, redirects, subshells, `if` and `for` | Asks, never trusted |

Two rules keep this honest:

- Only tiers 0 and 1 may run without a question, and only because the sandbox is the real boundary. The reader decides whether to ask, not whether something is safe. See [Sandbox limits](/safety/sandbox-limits/).
- A folder granted for reading only runs read-only commands.

The prompt shows the whole command with control characters and look-alike or invisible characters written out as visible escapes, so what you approve is what runs.

## Trusting a command

After you approve a tier 1 line, the chat can offer to trust it. A trusted rule is a command name plus subcommand, such as `pytest` or `git add`, saved under `shell.trusted`. A line runs without asking only if every part of it matches a rule.

## Where the tests are

- `tests/core/test_gate.py`, `tests/core/test_gate_rules.py` and `tests/core/test_gate_grants.py` cover the gate.
- `tests/core/test_shellrisk.py` covers the reader, including a test that a line is never less risky than any of its parts.
- `tests/tools/test_shell.py` covers how the shell tool uses the answer.

## Next

Continue with [Sandbox limits](/safety/sandbox-limits/).
