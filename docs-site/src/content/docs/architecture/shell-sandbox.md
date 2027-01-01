---
title: "The shell sandbox"
description: "How the shell tool reads a command, decides whether to ask, and then runs it inside an operating system sandbox."
---

The shell tool lets an agent run commands such as `git status` or `pytest`. Two separate defences guard it. A reader looks at the command text and decides whether to ask the user. Then, whatever the answer, the command runs inside a sandbox that the operating system enforces. The reader is a convenience to avoid needless questions. The sandbox is the real wall.

## The two layers

<svg role="img" viewBox="0 0 420 276" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Shell command path</title>
<defs><marker id="ss" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Risk reader: tier 0 to 4 or unclear</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#ss)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Ask the user, or refuse, or run</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#ss)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">srt-runner starts the command</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#ss)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">OS sandbox: folders, network, scrubbed env</text>
<line x1="210.0" y1="214" x2="210.0" y2="234" stroke="currentColor" stroke-width="1.5" marker-end="url(#ss)"/>
<rect x="4" y="236" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Output capped, redacted, audited</text>
</svg>

## Layer one: the risk reader

`src/agentos/core/shellrisk.py` reads a command line with its own small, strict parser, splits it at `|`, `&&`, `||` and `;`, and gives the line the tier of its riskiest part.

| Tier | Meaning | What happens |
|---|---|---|
| 0 read-only | `ls`, `cat`, `grep`, `git status` and similar | Runs without asking. |
| 1 project | Changes files or runs project code, and any command the reader does not know | Asks. The chat may offer to trust it for next time (`shell.trusted`). |
| 2 network | Reaches the network | Always asks, never trusted. |
| 3 destructive | `rm`, `chmod`, `kill`, `sudo`, `git push` | Always asks, never trusted. |
| 4 forbidden | Writing over a disk, piping a download into a shell, removing `/` | Refused with no question. |
| unclear | Substitutions, redirects, subshells, `eval`, inline code | Asks like tier 1 and can never be trusted. |

The word "unclear" is the design: anything the reader cannot understand with certainty asks. It only chooses between asking and not asking.

## Layer two: the sandbox

`src/agentos/tools/shell.py` runs every command through `srt-runner/runner.mjs`, a small Node program that uses Anthropic's open-source `srt` sandbox. `src/agentos/tools/runner.py` is the Python client that starts it and speaks a strict versioned JSON-lines protocol.

- The command may read and write only inside the allowed folders and its own scratch folder. Your home folder, the Sakha data folder, `.env*`, `.ssh` and keychains are denied both ways.
- It gets a scrubbed environment with no keys or tokens, no terminal, a time limit, and an output cap. Full output goes to the audit log.
- The network allowlist is empty by default (`shell.allowed_domains`). A blocked domain becomes a question to the user for that run only.
- On macOS it uses `sandbox-exec`. On Linux it needs `bubblewrap`, `socat` and `ripgrep`, and `agentos doctor` checks for them.

## Why it is built this way

- **Text reading is never a boundary.** A clever command can hide intent from any parser. So even tier 0 and tier 1 commands only run without a question because the OS sandbox holds them in.
- **Fail closed.** If the runner crashes, exits early or sends a bad message, the run fails and its processes are killed. There is no fallback to running unsandboxed.
- **A runner, not the srt command line.** The command-line tool mixes its debug output with the command's own error output, which a command could forge. The library API used by the runner reports violations on a separate channel.
- **The approval shows everything.** The prompt shows the full command, never cut short, with hidden and control characters written out so nothing can be disguised.

## Key files

| File | Role |
|---|---|
| `src/agentos/core/shellrisk.py` | The reader and tiers. |
| `src/agentos/tools/shell.py` | The tool, its sandbox config and env scrubbing. |
| `src/agentos/tools/runner.py` | The runner client and protocol. |
| `srt-runner/runner.mjs` | The Node side. |
| `docs/design/shell.md` | The full design, including the srt upgrade checklist. |

Limits of the sandbox are listed on [Sandbox limits](/safety/sandbox-limits/).

## Next

Continue with [The headless server](/architecture/headless-server/).
