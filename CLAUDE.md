# Sakha

## What this is
An open-source (Apache-2.0), agent-first personal assistant
runtime, written in Python. Think Jarvis: it has its own intelligence and tools, and it
does tasks on its user's behalf by voice, text or chat.

One app, two modes:
- **Local**: runs on the user's machine and can use its OS through the hands layer.
  v1: macOS. v2: Windows and Linux desktop.
- **Headless** (v1, Linux VPS): no screen. Agents, connectors and scheduled tasks.
  Local devices and the mobile app connect to it.

Single-user in v1. Don't hard-code the user into data models.

Features: agents and delegation, connectors (v1: Gmail, Drive, Calendar), standing
orders, OS control (cua-driver), voice (push-to-talk + wake word), Flutter mobile app,
MCP server and API for other agents, coding-agent delegation, monitoring and evals.

## Hard invariants
1. Agents act only on a user command or a standing order the user created.
2. Risky actions (send, delete, pay, credentials, anything public) always need user
   approval, on desktop or phone. Standing orders don't bypass this.
3. Every agent action is written to an audit log (who, what, when, result).
4. Secrets never appear in code, logs, docs or prompts sent to models.
5. OS control goes only through the hands contract. Agent code never calls a driver directly.
6. The brain only receives text. Speech-to-text runs on the client (phone or desktop).
7. Wake word detection runs on-device. No audio leaves the device before the wake word
   or push-to-talk fires.
8. Approvals come only from the user (CLI, desktop, phone). No caller (MCP or API
   client) and no sub-agent (coding agent) can approve its own or anyone's requests.

## Design docs
Before working on an area, read its doc in `docs/design/`. Keep it up to date when a
decision changes it.
- `models.md`: provider adapters, BYO keys, no vendor SDKs
- `shell.md`: shell tool, risk tiers, `srt` sandbox via `srt-runner/` (never unsandboxed)
- `os-control.md`: hands contract, cua-driver in `bounded` mode, macOS-first
- `integrations.md`: MCP server/API, coding-agent delegation (approval every time)
  Google Workspace only through Google's MCP servers. Never call Workspace REST APIs.
- `mcp.md`: MCP client, connectors, Google through Google's MCP servers, elicitation
- `deployment.md`: headless VPS setup, sudo allowlist, credentials
- `observability.md`: logging, metrics, dashboard, evals
- `ci.md`: GitHub checks on every pull request
- `mobile.md`: Flutter app, pairing, phone approvals
- `web.md`: browser interface, cookie session, CSP, two-step approvals
- `voice.md`: push-to-talk and wake word, on-device
- `settings.md`: config file defaults, who may change which setting

## Code style
- Python 3.13+, pinned in `.python-version`. Managed with `uv`.
- Type hints everywhere. `pyright` in strict mode must pass. No `Any` in `core`.
- Core types are frozen dataclasses or enums. `pydantic` only at boundaries (config,
  model API JSON, runner protocol).
- `asyncio` for concurrency. No threads unless a library requires it.
- `sakha.core` does no network or disk I/O and never imports `store`, `models`,
  `tools` or `cli`. A test enforces this.
- Errors are explicit exception classes per module. Never a bare `except:`.
- Minimal code: no speculative features, no exception subclass nobody catches separately,
  no wrapper type around a single value, no dead or unreachable branches, no duplicated logic.
- Text that can reach logs, the audit log or a terminal (ids, names, model text) rejects
  control characters, or is escaped before display.
- No raw invisible or bidi characters in source files. Write them as `\u` escapes.

## Testing
1. Tests come from the spec, not the code. Write acceptance criteria in `docs/PLAN.md`,
   write tests from them, and confirm they fail before implementing.
2. Never change, delete, skip, `xfail` or loosen an existing test to make code pass.
   If a test, eval case or fixture looks wrong, stop and ask me: say which acceptance
   criterion it checks and why the test, not the code, is wrong.
3. Assert behavior a user cares about. Don't assert whatever the code currently returns.
   A test that passes before the implementation exists is not a valid test.
4. Mock only external boundaries (HTTP, model providers, driver, runner, clock) with
   recorded fixtures. Never mock the unit under test.
5. Every bug fix starts with a failing test that reproduces it.
6. Use property tests (`hypothesis`) for parsers, the permission gate and the scheduler.
7. Run mutation testing (`mutmut`) per item, before calling it done, on security-critical
   code: the permission gate, agent loop, audit log, secrets and redaction, model adapters,
   the file and shell tools, the shell risk reader and the guard hook. All other code
   (screens, slash commands, glue) is covered once by the final mutation sweep (TODO item
   24), run one module at a time with no other agents running.
   Mutation runs only on GitHub (`gh workflow run mutation.yml`, at most 3 at once), never on
   the owner's Mac.
8. Tests live in `tests/`, mirroring `src/sakha/` (`tests/core/test_gate.py`). Test
   names start with the criterion id (`test_gate_3_assess_error_needs_approval`).
   Fixtures live in `tests/fixtures/`.
9. Test Sakha behaviour, not Python, the standard library or what pyright and ruff already
   enforce. No tests of private names, and no monkeypatching the module under test.
10. One test per behaviour. Prefer one property test over a long example list; keep only
    examples that cover a distinct boundary or category. No duplicate cases or helpers.
11. Acceptance criteria name only what a user or the invariants need. Don't write criteria
    that force tests of language behaviour or speculative features.
12. Mutation survivors: add the test to the existing test file (no `*_more.py` files).
    Skip survivors that are equivalent, cosmetic (message wording) or caught by pyright.
13. Developer scripts in `scripts/` get light tests only (main path, secret safety, exit
    codes) and no mutation testing. `check_licenses.py` is the exception: it guards rule 13.
14. Before calling an item done, review its diff for dead code, duplication and tests that
    can't fail, and remove them.

## Skills
- `spec-first-tests`: before implementing any feature or bug fix
- `blind-test-review`: after a feature's tests pass (uses the `blind-tester` subagent)
- `agent-evals`: when adding or running evals

## Build order
1. Core, agents, text chat (CLI), permission gate, audit log, logging
1b. Coding tools for the built-in agent: `edit_file`, `glob`, `search`, ranged reads, project notes, smart shell approval
2. Connectors: Gmail, Drive, Calendar
3. Standing orders (scheduler)
4. Headless server mode + API + monitoring
5. Eval harness
6. MCP server
7. (moved to v2: coding-agent delegation)
8. Hands contract + cua-driver adapter (macOS)
9. Voice (push-to-talk, then wake word)
10. Mobile app (Flutter)

v2: Coding-agent delegation (Claude Code, Codex), Windows and Linux desktop OS control, multi-user.

Current stage: step 1 (with 1b) is built; later steps are on their own step branches. `docs/TRACKER.md` and `docs/STATE.md` say where each stands. The full mutation sweep runs at the end of the project.

## Commands
- Install: `uv sync`
- Run: `uv run sakha` (`--help` lists commands, `--version` prints the version)
- Test: `uv run pytest` (live model tests are deselected; `uv run pytest -m live` runs them, only with the owner's yes)
- Lint: `uv run ruff check`
- Format: `uv run ruff format`
- Types: `uv run pyright`
- Mutation tests: on GitHub only, `gh workflow run mutation.yml -f ref=BRANCH -f targets='[...]'` (see `docs/design/ci.md`); `uv run mutmut run` is what the workflow runs
- Licenses: `uv run python scripts/check_licenses.py`
- API keys in `.env`: `uv run python scripts/check_keys.py` (prints status only, never a key)
- Runner install: `cd srt-runner && npm ci --ignore-scripts`
- Runner tests: `cd srt-runner && node --test`
- Evals: `uv run sakha eval`
- Mobile: `cd mobile && flutter test && flutter analyze && dart format .`

## Layout
```
pyproject.toml          uv project, license field, tool config (ruff, pyright, pytest)
src/sakha/core/       types, config, permission gate, redaction, agent loop. No I/O.
src/sakha/store/      SQLite audit log and task records
src/sakha/models/     model provider adapters
src/sakha/tools/      file tools, shell tool (via srt-runner)
src/sakha/cli/        the `sakha` command
src/sakha/skills/     skill files: parser, lock file, install, catalogue
src/sakha/connectors/ outside tool sources: any MCP server, and first-party connectors
src/sakha/family/    agent family: supervisor, message bus, budget governor, spawn tools
src/sakha/voice/      push-to-talk and wake word (text only leaves this package)
src/sakha/web/        browser interface: server-rendered pages, templates, one static script
mobile/                 Flutter app (Dart)
evals/                  eval cases and recorded replies
scripts/                developer scripts (license check, key check)
docs/                   plan, TODO, decisions, state, design docs, feature pages
srt-runner/             Node runner for srt (shell sandbox)
docs-site/              documentation website (Astro Starlight), published to GitHub Pages
tests/                  mirrors src/sakha/, fixtures in tests/fixtures/
```
Update this when the layout changes.

## Rules
1. If anything is unclear or you're unsure, ask me. Don't guess.
2. Never commit, merge or push on `main`, and never merge a pull request into `main`: `main`
   changes only through a pull request that I merge. On every other branch you may commit,
   merge and push (`.claude/hooks/guard.py` enforces this, and blocks force pushes, deleting
   remote branches and pushing secrets; never work around it). Commit messages say what
   changed, in plain English, the way a person would: no criterion ids, item numbers,
   library names or semicolon lists. Example: "Read and check the config file", not
   "Add parse_config (CFG 1, 2, 5, 6) with pydantic; item 5 done". See Workflow.
3. No AI attribution anywhere: code, comments, docs, commit text, PR text.
4. Plan first. Write the plan to `docs/PLAN.md`. I approve each step's plan once; inside an
   approved step the PM approves the item details (see Workflow). Don't change code before
   the plan is approved.
5. One-line comments, only where the code isn't obvious. Docstrings on public classes
   and functions are fine.
6. Keep code simple. After each change, explain it in 2 to 3 sentences in chat.
7. Keep `docs/PLAN.md` (what and why), `docs/TODO.md` (open work),
   `docs/DECISIONS.md` (one line per decision, with the reason) and `docs/design/` up to date.
   When a decision replaces an earlier one, mark the old line superseded. Keep item numbers
   in PLAN, TODO and DECISIONS in sync.
8. Be concise. Minimal dependencies: ask before adding a package.
9. Languages: Python by default. Dart/Flutter for the mobile app. JS on Node only for
   `srt-runner/`, plus the web interface's script. The web script may use a few well-known, actively maintained, allowlisted packages (for example Motion), installed once at a pinned version and copied into `src/sakha/web/static/`: no build step, no runtime npm, none on the approvals page. Each one needs the user's approval. The documentation site in `docs-site/` uses Astro Starlight (Node, two pinned packages, owner-approved 2026-12-31); Node builds it in CI only, never at runtime, and nothing from it ships in the product. Swift or other native code only for OS shims. Ask before using any
   other language.
10. Ask before anything risky: deleting data, network calls to new hosts, credentials.
11. A task isn't done until tests, ruff, pyright (strict) and the license check pass.
12. `pyproject.toml` has `license = "Apache-2.0"` and
    `license-files = ["LICENSE"]`. Other manifests (`package.json`, `pubspec.yaml`) use
    the same SPDX ID.
13. License allowlist for all dependencies, including transitive ones: MIT, MIT-0, Apache-2.0
    (incl. LLVM-exception), BSD-2/3-Clause, ISC, 0BSD, BlueOak-1.0.0, Zlib, Unicode-3.0, PSF-2.0, public
    domain/Unlicense/CC0, OFL-1.1 for font files only, and MPL-2.0 for unmodified third-party packages only (never
    copy, vendor or patch MPL-licensed files without asking). Ask about anything else
    (GPL, AGPL, LGPL, SSPL, unknown).
14. Explain every question to me in plain language first, say why it matters and what you
    recommend. Only ask about decisions that affect security, cost money, or are hard to
    undo. For everything else, pick your recommendation, record it in `docs/DECISIONS.md`
    and keep going. Give a 3-line summary after each TODO item. When a sub-agent asks,
    the PM answers the same way and escalates only what Workflow lists.

## Workflow
- **Branches:** one branch per build step (`cli`, `connectors`...), created from `main`
  before the first change. Each TODO item gets its own branch `<step>-<number>-<name>` (for example `cli-29-read-ranges`; git cannot have both `cli` and `cli/29`) in
  its own git worktree and is one pull request into its step branch, squash-merged: one
  commit per item, plain-English message. When every item is merged and tests, ruff,
  pyright and the license check pass on the step branch, the PM opens one pull request
  from it into `main` for me. The remote is `origin` (Hon3y9718/Sakha).
- **PM** (Opus 5.5) owns a step branch. It splits the step into items, writes each worker's
  brief (the files the item owns, its criteria, its limits), reviews every PR against rule
  14 and the invariants, asks for changes or squash-merges, and keeps `docs/PLAN.md`,
  `TODO.md`, `DECISIONS.md` and `STATE.md` (workers do not edit them). **Workers** (Sonnet)
  each do one item: tests first, code, mutation tests, then a PR that states the criteria
  covered, the test counts and the mutation result.
- **Scale:** up to 15 agents at once across all PMs, in waves of 4 to 6 items per step. Items that share a file run one after the other. `docs/STATE.md` says
  where each step is, so a new session can resume. On a usage limit the PM stops starting
  work, writes `STATE.md` and resumes later.
- **Testing cadence:** workers run their item's tests plus ruff and pyright, not the whole
  suite. A PM runs the whole suite once per step branch before opening its pull request, and
  the final test pass (`docs/PLAN.md`, TEST) runs everything once at the end. A failure is
  fixed at its cause, then only the affected area and one whole-suite run repeat.
- **Decisions:** the PM answers worker questions with its recommendation and records it in
  `docs/DECISIONS.md`. These always come to me: a new package, a new network host or
  credential, deleting data, anything touching `main`, hooks, settings or this file, a
  license change, weakening an invariant, and spending provider credit beyond the agreed
  budget. The PM may approve a change to an existing test only when it is an exact-list
  update that a PLAN criterion requires (recorded in `DECISIONS.md`); any change that
  loosens what a test checks comes to me.
- **Workers never** read `.env`, make real model or network calls, edit this file, the
  hooks or the settings, or touch `main`. Live checks and the blind review are run by the
  PM, one at a time.
- **Authorship:** commits use my git identity (the GitHub no-reply address) and never carry
  a co-author line or any "generated by" text, in commits or pull requests.

## Limitations
- Not a kernel or bootloader. It's a runtime on top of an existing OS.
- OS control is macOS only in v1. Don't add Windows or Linux desktop code until v2.
- Headless mode has no screen access.