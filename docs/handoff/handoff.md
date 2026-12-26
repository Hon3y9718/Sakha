# Handoff: start a fresh session here

Written 2026-12-26 (night, after the third usage-limit stop) by the previous top-level session (Claude Sonnet 5.5). It replaces the
2026-12-24 handoff. Read this file, then `CLAUDE.md`, `docs/TRACKER.md`, `docs/STATE.md` and `docs/TODO.md`. After that you can act as
the top-level coordinator without asking the owner to explain anything. The owner is called **Umesh** or **Boss** (chat only, never in
code, commits or docs).

**All PMs and workers are stopped on purpose** (the owner said "Stop", then "clear off all the PMs, I want to start fresh"). Nothing is
running. No mutation run is alive and `/private/tmp/agentos-mutmut.lock` was removed. Unfinished work is saved in branches and worktrees.
Old agent ids are gone: start NEW `pm` agents (section 6).

## 1. The owner and how to work with them
- Short, plain messages. A recommendation with every question; questions go in their own last paragraph. Ask only about security, cost or
  hard-to-undo things; decide the rest, record it in `docs/DECISIONS.md`. After each finished TODO item give a 3-line summary.
- Wants speed ("finish it quickly") but the machine (8 cores, 8 GB) and the 5-hour usage limit are the real limits. The limit stopped every
  agent three times. Keep **at most 2 PMs** at once to start, one worker per PM, one mutation run at a time across all PMs.
- **Plan first for everything.** Never touch `main` (the owner merges every PR into it). Never read `.env` or print a key.
- Anthropic and Groq have NO credit. Gemini, Together and OpenAI do. Live checks only after the owner's yes with a named model and budget
  (approved so far: `openai:gpt-4.1-mini`, $5 for evals and live checks; proposed $0.50 per live check).
- No AI attribution anywhere. Plain-English commit messages. Confirm before editing `CLAUDE.md`, `.claude/settings.json`, `.claude/hooks/`.
- Memory files: `/Users/umesh/.claude/projects/-Users-umesh-Desktop-AgentOS/memory/` (load automatically).
- The guard `.claude/hooks/guard.py` blocks `main`, `gh api`, force pushes, remote branch deletion and tag pushes by agents. Never work
  around it. If a call is blocked, tell the owner and give the command to run with `!`.

## 2. What AgentOS is
Agent-first personal assistant runtime in Python 3.14 (uv, ruff, pyright strict, pytest, hypothesis, mutmut; Node only for `srt-runner/`).
Apache-2.0, repo `Hon3y9718/Sakha` (origin; local `/Users/umesh/Desktop/AgentOS`). The hard invariants are in `CLAUDE.md` (approvals only
from the user, audit everything, no secrets anywhere, hands contract, text-only brain, on-device wake word). Feature pages: `docs/features/`.

## 3. What is in `main` today
Core, agent loop, gate, audit, chat CLI, file and shell tools, evals (recorded), web interface, setup wizards, standing orders,
`agentos remote`, CI/releases, MCP client (`agentos connectors`, live-checked), `--help`/`--version`/typo suggestions, hosting runbooks,
`docs/setup/` (Google OAuth steps), `docs/future-additions/`, `docs/TRACKER.md`. `main` does NOT have background `serve`, the first-run
fixes, the MCP server, delegation or Google yet: those are in the four step branches below.

## 4. The four step branches (state when stopped)
Each ends with ONE pull request into `main` for the owner. None is open yet. Workers: tests first, mutation per function on security code.

**`setup-ux`** (worktree `.claude/worktrees/setup-ux`, state in `docs/STATE.md` there). Merged into it: background server (#157),
`serve`/`stop`/`status`/`--logs` (#160), any casing and `-v` (#162), settings registry and token budget (#163), settings service (#167),
chat starts the server (#168), `agentos uninstall` (#171), `config diff`/`reset` and the full default file (#173), token budget end to end
(#170, fixes the "no price" first-run failure).
- **Open PR #174** (item 183: chat runs AgentOS's own jobs; 46 tests pass). Left: per-function mutation on `assess`, `_who`, `_action` in
  `src/agentos/tools/agentos.py`.
- **Open PR #180** (item 188: first-run fixes: complete config always written, plain config errors, key prompt names provider/key/page,
  doctor counts folder grants). Left: per-function mutation on `key_question_lines`, `parse_home_config`, `starting_config`
  (a runner script `scratchpad/mut188.sh` was killed; do not reuse it blindly).
- Not built: **189** (AgentOS knows its own web address; read-only `server_status` tool; eval case). Worker stopped before any commit.
- Moved to a second PR (re-ordering only, in TODO and DECISIONS): 177, 178, 179, 184, 185 (web Settings pages, pairing codes from chat, etc.).
- Then: whole suite, ruff, pyright, license check, open the `setup-ux` PR into `main`.
- **Owner must see these existing-test changes before the PR** (the PM listed them): in #180 two tests now expect the full default file
  (`test_cfgx_7_set_with_no_config_file_...`, the no-file block of `test_net_9_a_config_that_is_already_invalid_...`);
  `test_case_3_run_text_reaches_the_task_exactly_as_typed` now skips the text `-` (stdin); `tests/support/serve_process.py` runs
  `serve --foreground`; the default dollar limit is now None in `tests/core/test_config.py`; three audit details in
  `tests/cli/test_config_set.py` gain `from` (these last two were pre-approved exact-list updates). Rule: anything that loosens a test
  comes to the owner; check each of these is only an exact update, say so plainly, ask.
- Owner decisions pending: shorten `agentos setup` to two questions (changes pinned `test_wiz_5_*` tests; needs a yes); add `settings.md`
  to the CLAUDE.md design-docs list (needs a yes; show the exact line); the optional CLAUDE.md Commands line for `--help`/`--version`.

**`mcp-server`** (state `docs/STATE-mcp-server.md` on the branch). Merged: 79 (#169), 116 (#175), 153 (#178), 134 `agentos pair` with QR (#182).
Left: **117** (`agentos mcp` bridge and `POST /mcp`): code written, local only (not pushed), branch `mcp-server-117-bridge`, worktree
`agent-a697b5285aa279d42`; needs one per-function mutation run, then a PR. Then whole suite and the `mcp-server` PR into `main`.
Live check 120 (Claude Code as a caller) is prepared in the state file; needs the owner's yes ($0.50, `gpt-4.1-mini`).

**`delegation`** (state `docs/STATE-delegation.md`). Merged: 49 spike (#166), 67 core (no PR, remote was down). Item **50** (workspace copy
safety fix; local WIP commit on `delegation-50-workspace`, worktree `agent-a66d086b6cd8b5191`): must end with a test that the host repo's
config, remotes and branches are unchanged even if the folder argument is lost, and every git call uses an explicit absolute folder.
Item **71** (Claude Code adapter; WIP a3f1c3e, worktree `agent-a34556d9375dbca11`): rerun tests, mutation on `_block_kind` only, PR.
Then 72 (Codex; Codex is not installed), 73, 88, live 96 (needs the owner's yes and budget).

**`connectors-b`** (state `docs/STATE-connectors.md` on the branch; runbook `docs/deploy/LIVE-147-GOOGLE.md`). Merged: 143 (#176 tool table),
145 (#177), 145b (local), 146 (#179, 42 safety tests). Item **144a** (Google sign-in) is uncommitted in worktree
`agent-ac1036d7df7ef4fb5`, branch `connectors-b-144a-google-signin`; its edits are all there (`googleauth.py`, tests, fixtures, small changes
to `config.py`, `mcp_http.py`, `mcpservers.py`); it added tests only (no existing test changed). Left: finish, mutation, PR; then 144b
(`connect google`, `disconnect google`, `connect drive-folder`, `connect calendar-ical`), 174 (keep-this-host offer), whole suite, PR into `main`.
The owner approved host `calendar.google.com` for `connect calendar-ical` ONLY (iCal feed the user pastes). Nothing has contacted Google.
Live 147 needs the owner's OAuth app (`docs/setup/google-oauth.md`) and a yes.

## 5. Not started (order: hands, voice, mobile, hosting, final sweep, then hosted accounts)
Hands (step 8; owner installs the pinned cua-driver), voice (step 9; engine downloads and hosts need approval; microphone check by owner),
Flutter mobile (step 10; Dart packages need approval; a real phone), hosting items 58, 76, 94, 162 (the owner must choose and create the
host: recommended Hostinger KVM 2 Mumbai monthly, or a free Pi/Mac for a demo; AWS EC2 was NOT launched), final mutation sweep (item 24: one
module at a time, nothing else running). **Hosted accounts spike (`docs/future-additions/`): only after every step above is done. The owner
said "Not before".** Rough total: 3 to 5 weeks; see `docs/TRACKER.md`.

## 6. How to run the team
Roles: you = coordinator (Sonnet); **PM** = one Opus agent per step branch (`subagent_type "pm"`); **worker** = Sonnet per item in its own
worktree; **reviewer** = read-only, use before each step's PR into `main`. Definitions in `.claude/agents/`. PMs squash-merge item PRs into
the step branch (never `main`), keep their own state file, run the whole suite once, then open ONE PR into `main`.
**Resuming a step:** start a NEW `pm` with a brief: step and branch, "read the state file named above, `git log origin/<branch>`,
`gh pr list`, `git worktree list`", the items left, the unfinished worktree paths, the limits (2 workers max at first, one mutation run at a
time), and the report format (max 25 lines). Tell it which existing-test changes already need the owner's eye.
**Suggested order:** wave 1 = `setup-ux` and `mcp-server` (closest to done, most useful to the owner); wave 2 = `connectors-b` and
`delegation`; after each step PR is open, start the next unstarted step. Per-step checks before the PR: whole suite, `ruff check --no-cache`,
`ruff format --check`, `pyright`, `uv run python scripts/check_licenses.py`, then a reviewer.
**Mutation lock:** the shared folder `/private/tmp/agentos-mutmut.lock`; take it with `mkdir`, remove it with `rmdir` when done; if it is held
and no `mutmut run` process is alive for 10 minutes, it is stale (check `pgrep -f "bin/mutmut run"`). Whole-package mutmut runs crash:
run per function `uv run mutmut run --max-children 2 "agentos.x.xǁClassǁmethod*"`.

## 7. Traps learned the hard way
- **The `origin` remote vanished** once (2026-12-26 00:00): a mutation run of a test that calls `git remote remove` escaped its temp folder.
  Tests that call git must use throwaway temp folders with explicit absolute paths; `uninstall` tests use temporary homes and the test
  terminal refuses to run outside programs. Review every diff for this.
- Two PRs merged separately can break `main` together (the `connectors` row missed `example` after #155 and #156): the owner was told to turn
  on "Require branches to be up to date before merging" in GitHub. Check it is on.
- macOS: `sed -i` and `timeout` do not work as on Linux; use python. `gh pr merge N --squash --delete-branch "--subject=<text>"` (the `--subject=`
  form matters to the guard).
- The usage limit stops all agents mid-work; their uncommitted work stays in their worktrees. Resume, do not redo. `ruff` caches hide errors:
  use `--no-cache` before a PR. The harness "task failed: usage limit" notices mean exactly that.
- A stash entry "handoff prompt, parked so main is clean" exists in the shared stash. It is obsolete (this handoff replaces it); ask the owner
  before dropping it. Never use bare `git stash pop`.
- There are about 100 old worktrees under `.claude/worktrees/` (merged or abandoned). Ask the owner before deleting any; some hold
  unfinished work (listed in section 4).
- A stale `.git/rebase-merge` record from an old `cli` rebase may remain. Do NOT run `git rebase --abort` (it would move `cli` back to
  e91ce53). The owner has not answered whether to `rm -r .git/rebase-merge`.

## 8. Machine and accounts (do not change without the owner)
- **AWS:** only profile `UmeshsIAMAWSProfile` (IAM user `umesh-iam-user`, EC2-only, account 512873192584, ap-south-1). Never use root. No instance
  exists. A key pair `agentos-ec2-setup` and security group `sg-0c408082c5aef978f` exist (free). The Agent Toolkit for AWS was NOT installed.
- **Plugins:** Cloudflare and Hostinger are signed in for read-only use. Anything that changes an account (DNS, deploys, purchases, deletions)
  goes to the owner first. The owner has no Hostinger VPS.
- The owner's `~/.agentos/config.toml` was repaired by hand once (backup `config.toml.backup`); `~/.agentos/` and the keychain entry were
  cleared earlier on purpose for first-run testing, and `agentos uninstall` now exists.

## 9. The owner's own to-do list (remind politely, never do for them)
1. Merge the step PRs when they arrive; keep GitHub branch protection on and add "require up to date".
2. `chmod 600 .env`. 3. Create the Google OAuth client (`docs/setup/google-oauth.md`), then approve live 147.
4. Approve live 120 and 96 with a model and budget. 5. Choose and create the host. 6. Decide Flutter and the voice engines (new packages/hosts).
7. Create the GitHub `release` environment and the `v0.0.0.1` tag. 8. A microphone check when voice is ready. 9. In their own checkout:
   `git pull --ff-only origin main` and `uv sync`.

## 10. First 10 minutes in the new session
1. Read this file, `CLAUDE.md`, `docs/TRACKER.md`, `docs/STATE.md`. Do not start agents yet.
2. `git fetch origin`, `gh pr list --state open`, `git worktree list | wc -l`, `ListAgents` (expect none), `uptime`, `sysctl vm.swapusage`.
3. Tell the owner, in a few lines, where things stand, then start wave 1 (two PMs) with the briefs in section 6. Ask only what is listed as
   an owner decision.
4. Keep `docs/TRACKER.md` current whenever a step merges or a decision changes.
