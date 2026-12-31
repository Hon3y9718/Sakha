# State: step 7, coding-agent delegation (`delegation`)

Step branch `delegation`, from `main` on 2026-12-25, worktree `.claude/worktrees/delegation`.
At most 2 workers at once (shared 8 GB machine); mutation runs one at a time under the lock
folder `/private/tmp/agentos-mutmut.lock`.

| Item | What | State | PR |
|---|---|---|---|
| 49 | spike (PM) | merged; Codex not installed, Claude Code checked | #166 |
| 67 | core: request, approval text, interface, `[coding_agents]` | merged (squashed while the remote was missing, so no PR); 33 tests | none |
| 50 | tools: the separate copy, diff, branch back, DELEG 4 folder check | stopped by the owner 2026-12-26; local WIP commit on `delegation-50-workspace` (worktree agent-a66d086b6cd8b5191); next: check the git init plus fetch fix and the host-repository safety test are in, mutation on `finish` and `_git`, then PR | |
| 71 | Claude Code command line and event reader | paused (machine load): local WIP a3f1c3e; next: rerun tests, mutation on `_block_kind` only, then PR | |
| 72 | Codex command line and event reader (unverified: not installed) | after 67 | |
| 73 | `delegate_coding` tool | after 67 and 50 | |
| 88 | chat: register, progress, result, `/status` | after 73; the hands parts wait for item 82 | |
| 96 | live check | only after the owner's yes and a named budget | |

Waiting on the owner: Codex install (or not), a one-time Claude Code login into the separate
config folder to check the keychain from inside srt, the coding agents' hosts, item 96's budget.
