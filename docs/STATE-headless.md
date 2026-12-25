# State: headless (build step 4)

Branch `headless`, created from `origin/cli` on 2026-12-23. PM notes so a new session can resume.
Plan: PLAN "Headless server (SRV)", SRV 1-39; items 45, 56, 57, 58, 65, 68, 69, 70, 75, 76, 94.

| Item | What | Branch | PR | State |
|---|---|---|---|---|
| 45 | devices, codes, hashed tokens, revoke, store, failure limiter | headless-devices | #51 | merged |
| 56 | pending approvals for devices, desktop and phone channels | headless-pending | #57 | merged |
| 57 | prices, cost in logs, spend limit, `[server]` and `[prices]` config | headless-prices | #54 | merged |
| 58 | Linux sandbox on the VPS | | | runbook the owner runs; waits for the owner's yes and the instance |
| 65 | HTTP API: auth, pairing, tasks | headless-api | #58 | merged |
| 68 | approvals and event stream routes | headless-events | #67 | merged |
| 69 | metrics, health, monitor text (command registered in 70) | headless-metrics | #64 | merged |
| 70 | `agentos serve`, `agentos devices`, `agentos monitor`, meter wiring | headless-serve | #70 | merged |
| 75 | `agentos remote` | headless-75-remote | #78 | merged |
| 76 | deployment, credentials, `serve --check` | | | after 58, 70 |
| 94 | live end to end on the VPS | | | runbook the owner runs, last |

Notes:
- Chat's agents panel (20g) did not change `core/approval.py`, so 56 starts now.
- Voice (PR #41 on `voice`) already changes `core/config.py` and `core/task.py` ahead of the build order; 57 adds whole new sections at the end of `Config`, so the merge into `main` is an append.
- `cli` merged in 2026-12-23 (web interface plan, WEB 1-24, items 121-128). When 65 (tasks API) and 68 (event stream) are both merged here, send the user a one-line note so the web PM can start. Keep `server/app.py` route mounting one line per module and `UserChannel` a plain enum, so web adds one line and one `web` value.

## Stopped 2026-12-24 (session closed)
- Merged into `headless`: 45 (#51), 57 (#54), 56 (#57), 65 (#58), 68 (#67), 69 (#64); `cli` merged in with chat's work (meter kept in `with_system_prompt`, test added). Full suite 3155 passed, ruff, pyright and licences clean at f24a751.
- In flight: item 70 (`agentos serve`, `devices`, `monitor`, meter wiring, spend refusal of new tasks), worker in worktree `.claude/worktrees/agent-ab9a47d410733f218`, branch `headless-serve`; it was just started, so expect uncommitted or no work: check `git status` there, then resume the worker or start a new one with the same brief (see this file's row 70 and PLAN SRV 1, 21, 23-27).
- Next: 75 (`agentos remote`, after 70), 76 (deployment, after 58 and 70). 58 and 94 need the user's VPS. The web interface PM may start from `headless` (told the coordinator).

## Resumed 2026-12-24
- Item 70: the earlier worker left uncommitted work in `.claude/worktrees/agent-ab9a47d410733f218` (134 tests, ruff and pyright passing). A new worker is finishing it in that worktree: test gaps for SRV 1, 21 (running task, no price), 27; mutation; PR into `headless`.
- 75 waits for 70 (both change `cli/commands.py`). 76 waits for 58 (VPS) and 70.
- Item 70 merged (PR #70): 1750 tests in server, store, cli and core passed, ruff, pyright and licences clean. Item 75 started in `.claude/worktrees/headless-remote`.
- `origin/main` (step 1, squash-merged as PR #2) merged into `headless`: main is `cli` plus two workflow files, so `cli` was merged first and main recorded with an ours-merge plus those two files.
- Item 75 merged (PR #78): tests/cli and tests/server 964 passed, ruff, pyright and licences clean. Left: 58 and 94 (the user's VPS), then 76 (after 58). Nothing running.

## Merged with main 2026-12-25
- `main` (web, evals, wizards, folder trust, standing orders) merged into `headless`. Main already held headless up to item 70 (the web step was built from it), so main's files were kept and only item 75 (`agentos remote`) was laid on top; its three forms are rows of the one table in `cli/usage.py`. No existing test changed. One pull request from `headless` into `main` is open for the owner.
- Left, all on the owner's VPS: 58 (Linux sandbox), then 76 (deployment, `serve --check`), then 94 (live end to end, after the owner approves the model and its cost). Each is a runbook the owner runs in their own SSH session; agents never get the VPS login, SSH access or its keys (owner rule, PR #133). Nothing running.
