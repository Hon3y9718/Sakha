# Handoff: start a fresh session here

Written 2026-12-24 (updated at session end) by the previous top-level session (Claude Sonnet 5.5). Read this file first, then `CLAUDE.md`,
`docs/STATE.md`, `docs/TODO.md`. After that you can act as the top-level coordinator without asking the owner to
explain anything. The owner is called **Umesh** or **Boss** (chat only, never in code, commits or docs).

## 1. The owner and how to work with them
- Plain language, short. Explain why a question matters and give a recommendation. Ask only about security, cost or
  hard-to-undo things; decide the rest, record it in `docs/DECISIONS.md`, and keep going.
- After each finished TODO item give a 3-line summary. Report news from agents in one or two lines, no recaps.
- Wants speed: parallel agents (cap 15 at once), but we hit the **usage limit twice** (resets ~every 6 h). Keep load down:
  paused steps stay paused until told. After a limit, resume agents from their state files (see section 7).
- **Plan first for everything** (CLAUDE.md rule 4), including tooling and one-line requests. A late plan is not a plan.
- Never read `.env` or print a key. Keys are only read by code through the secret store. Anthropic and Groq accounts have
  **no credit**; Gemini, Together and OpenAI do (live checks only after the owner's yes and a named model).
- No AI attribution anywhere (commits, PRs, docs). Commits use the GitHub no-reply email already set in this repo.
- Never commit, merge or push on `main`; the owner merges PRs into `main`. Everything else you may commit and push.
- Confirm with the owner before editing `CLAUDE.md`, `.claude/settings.json` or `.claude/hooks/` (show the exact text).
- Memory files live in `/Users/umesh/.claude/projects/-Users-umesh-Desktop-AgentOS/memory/` (question policy, provider keys,
  how to address the owner). They load automatically.

## 2. What AgentOS is
Agent-first personal assistant runtime in Python 3.14 (uv, ruff, pyright strict, pytest, hypothesis, mutmut; Node only for
`srt-runner/`). Apache-2.0, public repo `Hon3y9718/Sakha` (origin; local folder `/Users/umesh/Desktop/AgentOS`).
Hard invariants (CLAUDE.md): agents act only on a user command or standing order; risky actions always need the user's
approval; every action audited; secrets never in code, logs, docs or prompts; OS control only through the hands contract;
brain gets text only; wake word on-device; approvals only from the user, never from any caller or sub-agent.
One page per feature for users: `docs/features/` (index in `docs/features/README.md`).

## 0. UPDATE AT SESSION END (read this first; it overrides older lines below)
- **PR #2 (`cli` -> `main`) is READY FOR REVIEW.** One whole-suite pass on `cli` was green (2914 tests, pyright, ruff, format,
  licenses, 31 runner tests). #62 (forbid wipe/shutdown commands), the chat extras (#56), the Gemini fix (#52) and all review fixes
  are merged into `cli`. The owner reviews and merges PR #2; do nothing to it.
- **Headless (`headless` branch):** merged: devices/tokens, spend limit, pending approvals, tasks API (#58), approvals and event stream
  (#67). Open: metrics (#64, `headless-metrics`). Still to do: `serve`/`devices` commands, `agentos remote`, deployment, Linux sandbox on a VPS
  (owner creates it).
- **Headless detail (from its PM at session end, state in `docs/STATE-headless.md` on `headless`, tip e7f51a7):** merged PRs #51, #54, #57,
  #58, #67, #64; full suite on `headless` 3155 passed, checks clean. In flight: item 70 (`agentos serve`, `devices`, `monitor`, spend limit
  wiring) in worktree `.claude/worktrees/agent-ab9a47d410733f218`, branch `headless-serve` (barely started). Next: 75 (`agentos remote`),
  76 (deployment). Items 58 (Linux sandbox) and 94 (live end-to-end) need the VPS the owner creates.
- **Web interface PM was started** (branch `web`, cut from `origin/headless`, items 121-128, state in `docs/STATE-web.md`). Check
  `git log origin/web` and `docs/STATE-web.md` and resume it with a new `pm` if it stopped.
- All agents were stopped at session end. Unfinished work is in branches and worktrees (`git worktree list`); resume as in section 7.
- Open questions waiting for the owner (ask, with a recommendation each):
  1. CLAUDE.md lines proposed by the `cli` PM: Current stage ("step 1 (with 1b) built and in review as pull request #2; the full mutation sweep
     runs at the end of the project."), Commands (`cd srt-runner && npm ci --ignore-scripts`; `uv run pytest -m live`), Layout (`scripts/`, `docs/`).
  2. Plan a **safe git tool** (status, diff, log through our own code): read-only git cannot run in the sandbox because `.git/config` is
     read-protected. Recommended: yes.
  3. Plan **"tool logins"** (credentialed CLIs like `gh`, `vercel`): keychain token handed only to the exact registered command, only that
     tool's hosts, subcommands sorted into free / ask / forbidden, scoped tokens recommended, never the whole login in the shell. Also a
     GitHub MCP connector as the first-class alternative (connectors Part A). Recommended: plan both after the web interface.
  4. Voice licenses (0BSD, 3 overrides, model hash look-up), hands driver spike yes, owner-created Google OAuth app and VPS.
  5. A blind review of the gate, shell tool and agent loop with a stronger model was not possible (Gemini/OpenAI unusable); do later.
- Known limits to tell the owner when relevant: `git log -p` with no path can show a committed `.env`; the guard treats a detached HEAD
  (mid-rebase) as `main`.

## 3. Branch and PR map (as of this handoff; section 0 overrides)
- `main`: only the owner merges into it (via PR). Has the Claude GitHub workflow files (owner installed `/install-github-app`).
- `cli`: **step 1** branch. Contains: agent, gate, audit, logging, model adapters, `/model`, keys, file tools (list, read with
  ranges, write, edit, delete, glob, search), shell tool + srt sandbox + risk tiers + trust, project notes, reply limit, the
  four review fixes, guard hook, plans for all later steps, feature docs, and (merged 2026-12-24) the **chat extras**
  (skills, agents panel, input extras). Draft **PR #2 `cli` -> `main`** is the owner's review target.
- Open PRs at handoff: #2 (cli->main, READY), #64
  (`headless-metrics` -> headless), #50 (`evals-grade` -> evals, paused), #44 (`orders-schedule` -> orders, paused),
  #11 (`ci` -> cli, CI workflow, **left as is by the owner's order**, conflicting).
- Step branches: `headless` (active), `evals`, `hands`, `voice`, `orders`, `connectors` (all five **paused**, state saved),
  `chat` (finished, merged). Plan branches `plan-*` are stale (plans were merged into `cli`). `ci` holds the GitHub CI work.
- Item branches are named `<step>-<number-or-name>` with a hyphen, never `<step>/<x>` (git cannot have both `cli` and `cli/29`).

## 4. Where each step stands
| Step | Status |
|---|---|
| 1 `cli` | DONE: built, merged, PR #2 ready for the owner (see section 0). #62 forbid-wipe merged. Blind review (item 23) ran on Gemini flash (found and fixed a real Gemini bug; gate and shell areas not blind-reviewed because Gemini did not call the write tool; reported plainly). Item 24 (mutation sweep) moved to the very end of the whole project. |
| Chat extras | Done and merged into `cli` (PR #56). |
| 4 `headless` | Active. Merged: devices/tokens (#51), spend limit (#54), pending approvals (#57), HTTP API (#58). In flight: event stream (`headless-events`), metrics (#64). Next: approvals+stream routes, `serve`/`devices` commands, remote desktop client, deployment, Linux sandbox on a real VPS (needs the owner). Tell the owner when the tasks API and event stream are merged: then the web PM can start. |
| 5 `evals` | Paused. Merged: case files, replay+recorder, report, first cases. Open: #50 grading (reviewed, fix pushed, needs full run + merge). Waiting: `agentos eval` command (also edits pyproject/commands), live recording (owner's yes, $5 budget). |
| 8 `hands` | Paused. Merged: core rules (#45). Uncommitted MCP-client work in worktree `agent-ad13568a49e721381`. Waiting: owner's yes for the cua-driver spike (downloads from GitHub). |
| 9 `voice` | Paused. Merged: audio interfaces, setup logic, core logic. Uncommitted push-to-talk session in worktree `agent-a9c67210ff7f74633`. Owner decisions pending: allow 0BSD license, approve 3 license metadata overrides (pywhispercpp, tqdm, charset-normalizer), let the PM look up model hashes (huggingface.co, alphacephei.com). |
| 3 `orders` | Paused. PR #44 open; year-range fix (2000-2999 + never-raises property test) uncommitted in worktree `agent-a906dff8bfaf94e45`. Items touching `core/task.py`/`core/agent.py` now unblocked (chat is in cli). |
| 2 `connectors` | Paused. Part A (MCP client) only: 3 workers' uncommitted work in worktrees `agent-ab630ed0431296da2` (rules, `core/connectors.py`), `agent-aa3f620ed29d87821` (`core/mcp.py` reader), `agent-af0b5d842b28e6163` (runner long-running mode). Parts B (Google) and C (MCP server) wait until after the web interface. |
| Web interface | Plan merged (WEB 1-24, items 121-128). Not started: starts after headless API + event stream. Goes BEFORE Google connectors and the MCP server. |
| 7 delegation, 10 mobile | Plans merged. No PM yet (need headless API / spike). |
Numbering: TODO items 1-41 step 1 and review fixes; 42-43 CI (on branch `ci`); 44-99 the seven merged plans (build order at the top of that
block in `docs/TODO.md`); 100-120 connectors+MCP (CONN); 121-128 web. Full per-plan summaries: `docs/PLANS-AT-A-GLANCE.md`.

## 5. Approved decisions that matter (details in `docs/DECISIONS.md`)
- All nine plans approved "as recommended", plus connectors reworked: **MCP client first** (any MCP server can be added),
  Google (Gmail/Drive/Calendar) as connectors on top, MCP **server** last. Web interface before Google and MCP server.
- Web interface: browser client of the headless API; one small hand-written script allowed (rule 9), no npm; voice in browser
  out of scope; native Mac app is a later option.
- Mutation testing (rule 7): per item only for security-critical code; the rest in the final sweep at the very end.
- **Testing cadence** (CLAUDE.md Workflow): workers run only their item's tests + ruff + pyright; PM runs the whole suite once
  per step branch; final test pass `docs/PLAN.md` TEST (gate: all merged, no PRs open, no agents running; static checks, full
  suite, CI once, live checks, mutation sweep, owner's 10-minute hands-on list).
- Live model calls approved: shell/coding live checks on OpenAI `gpt-4.1-mini` (done, passed), blind review on Gemini
  `gemini-2.5-flash` (done). Budgets (owner approved as recommended): evals $5, hands live <$1, delegation 2 runs x $1 per agent,
  connectors live ~ $1, daily spend limit default $1 on the server.
- Packages approved: PyYAML (done), Starlette + uvicorn (for the HTTP API; headless PM added them), `sounddevice` and the voice
  engines (whisper.cpp binding, Vosk 0.3.44) once license overrides are approved. Network hosts approved: api.github.com,
  codeload.github.com, gitlab.com (+ any https host, asked on every install), and those listed in each plan.
- Sandbox risk tiers: 0 read-only runs free; 1 asks once and can be trusted; 2 network, 3 destructive always ask; 4 refused.
  Owner approved moving `rm -rf /`, home wipe, shutdown/reboot/halt/poweroff to tier 4 (PR #62). `chmod` and ordinary `rm` stay tier 3.

## 6. The owner's own to-do list (remind politely, never do for them)
1. Turn on **GitHub branch protection for `main`** (require a PR, 0 approvals, no force pushes). The guard hook is only a guardrail.
2. `! chmod 600 .env` (still outstanding).
3. Before the connectors live check: create their own Google OAuth app (free, "In production"). Before the headless live check:
   create the VPS themselves (agents never get its login). Before mobile release: pick the app id. Pick the push-to-talk key.
4. Optional: a second GitHub account for real review approvals; decide whether to remove the old `thin-docs`/`license` worktree.
5. Review and merge **PR #2** when it is marked ready. Later: PRs for each other step into `main`.

## 7. How to run the team (what the previous session did)
Roles: **you** = top-level coordinator (Sonnet). **PM** = one Opus agent per step branch (`subagent_type "pm"`). **worker** = one
Sonnet agent per item in its own worktree (`subagent_type "worker"`, `isolation "worktree"`, run in background). **reviewer** =
read-only Opus (`subagent_type "reviewer"`, independent deep reviews; found real security issues once, worth repeating before
each step's PR to `main`). Definitions: `.claude/agents/{pm,worker,reviewer}.md`; the PM owns docs, workers never edit CLAUDE.md,
`.claude/`, PLAN/TODO/DECISIONS/STATE, never read `.env`, make no real model/network calls, never change an existing test.
Per-step flow: PM creates the step branch from `origin/cli` (or `main` after step 1 merges), splits into items, starts workers (max 3
each), reviews each PR (rule 14), squash-merges with `gh pr merge N --squash --delete-branch "--subject=<plain English>"` (the
`--subject=` form matters: the guard misreads a separate argument), keeps its own `docs/STATE-<step>.md`, runs the whole suite once, opens ONE PR
for review. Escalations to the owner only: new package/host/credential, deleting data, anything touching `main`/hooks/settings/
CLAUDE.md, license change, weakening an invariant, loosening an existing test, provider credit beyond the approved budget.
**Resuming a paused or limit-stopped PM:** in a fresh session old agent ids are gone, so start a NEW `pm` with a brief that says:
step name and branch, "read docs/STATE-<step>.md, `git log origin/<branch>`, `gh pr list`, `git worktree list`", the items and their
plan section (`docs/PLAN.md`), the unfinished worktrees (section 4), the limits above, and the final-report format (max 25 lines).
Workers with uncommitted work: new `worker` told to continue inside the existing worktree path.
Agent limits: at most 15 at once; the previous session used about 8 PMs + 5 workers and still hit the usage limit; prefer 3-4 PMs.
News watch: a Monitor running a 45-second poll loop printed one line per change (PR list via `gh pr list --state all`, new
`origin/cli-*`/`origin/chat*` branches, `git worktree list`, new commits on origin/cli and origin/chat, state-file changes). Recreate it
as a small bash script if wanted; the Monitor tool expires every 30 minutes and must be re-armed.

## 8. Tools, commands, traps (learned the hard way)
- Checks: `uv run pytest -q` (live tests deselected; `-m live` uses real keys), `uv run ruff check`, `uv run ruff format --check`,
  `uv run pyright`, `uv run python scripts/check_licenses.py`; runner tests `cd srt-runner && node --test`. **ruff caches hide errors:
  use `--no-cache` before opening a PR.**
- Mutation testing: whole-package `mutmut` runs crash (-11). Run per function/class: `uv run mutmut run --max-children 2 "agentos.x.xǁClass
  ǁmethod*"` (module-level underscore functions are `x__name*`). Modules tests import but mutmut does not mutate must be in `also_copy`.
- Guard hook `.claude/hooks/guard.py` (tests `tests/scripts/test_guard.py`): allows commit/merge/push off `main`; blocks main, force
  pushes, deleting remote branches, unlisted `gh` commands, `gh pr merge` into main, secret-looking pushes, wildcard/renamed pushes
  to main. It can mis-block a command that merely contains blocked text (split the command), and treats a detached HEAD as `main`
  (check `git branch --show-current` first). `gh api` is blocked; `gh run view/list` is allowed.
- If a PR into `cli` shows CONFLICTING because cli moved (docs files): create a worktree from `origin/cli`, cherry-pick the PR's own
  commit(s), resolve doc conflicts by keeping both sides, push as a new branch, open a new PR, merge, close the old one. Done 4 times.
- GitHub CI (`ci` branch / PR #11): Ubuntu Python checks pass; macOS runner jobs are slow or get cancelled; the runner tests fail one
  test on GitHub macOS (sandbox violation report) and the Linux sandbox does not start on GitHub Ubuntu (plan CI 9, item 43). Owner
  said leave CI as is; do not spend tokens on it unless asked.
- Worktrees live under `.claude/worktrees/`. Stale ones are left for cleanup at the end (ask before deleting anything not yours).
- Commit from inside a worktree with plain `git` (the `git -C` allow rules were never added; a classifier blocked worker commits twice
  until the owner said "let agents commit").
- The Claude Code usage limit stops all agents mid-work; their uncommitted work stays in their worktrees. Resume, do not redo.

## 9. First 10 minutes in the new session
1. Read this file, `CLAUDE.md`, `docs/STATE.md`, `docs/STATE-chat.md`, the top of `docs/TODO.md`, last 60 lines of `docs/DECISIONS.md`.
2. `git fetch origin; git branch -r; gh pr list --state open; git worktree list`; check which agents (if any) are alive with `ListAgents`.
3. Step 1 needs no PM now: PR #2 is ready and the owner reviews it. After the owner merges it, new step branches may start from `main`.
4. Start the `headless` PM again if it is not running (event stream, then routes, commands, deployment). When the tasks API and event
   stream are in, start the web PM (items 121-128).
5. Keep voice, hands, evals, orders and connectors paused until the owner says resume (then resume in this order: evals #50 and
   `agentos eval`; orders; connectors Part A; hands spike yes; voice licenses). Ask for the owner's yes before any live call.
6. Report to the owner in short plain messages, with a recommendation for every question.
