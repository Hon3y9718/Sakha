---
title: "PM and worker workflow"
description: "How the build is split between a PM, workers and a reviewer, how branches and pull requests flow, and where the owner steps in."
---

Sakha is built by several AI agents working in parallel, each with a narrow job, under rules the owner set in CLAUDE.md. One agent plans and reviews (the PM), others each build one small item (workers), and an independent reviewer tries to break the result. The owner approves each step's plan once, and merges the final pull request into `main`. No agent ever merges into `main`. This page shows who does what and how the work moves, so you can follow the history or run it yourself.

## The roles

| Role | Job | Limits |
|---|---|---|
| Owner | Approves each step's plan, decides anything listed below, merges pull requests into `main`. | |
| PM | Owns one step branch. Splits the step into items, writes each worker's brief, reviews every pull request, squash-merges into the step branch, keeps the plan, TODO, decisions and state files current. | Never merges into `main`. Escalates what CLAUDE.md lists. |
| Worker | Builds exactly one item: tests first, then code, mutation tests where required, then opens a pull request. | Does not edit the plan or state files, CLAUDE.md, hooks or settings. Never reads `.env`, makes real model or network calls, or touches `main`. |
| Reviewer | Reads merged code read-only and tries to break it with real inputs. Reports verified findings by severity. | Cannot edit, commit or push. |
| Blind tester | Writes adversarial tests from a spec without reading the code. | Reads only the brief, docs and tests. |

The role files are in `.claude/agents/`, and the skills they use (`spec-first-tests`, `blind-test-review`, `agent-evals`) are in `.claude/skills/`.

## How an item flows

<svg viewBox="0 0 720 150" role="img" aria-labelledby="flow-title" xmlns="http://www.w3.org/2000/svg">
  <title id="flow-title">An item goes from a brief to a worker, a pull request into the step branch, a PM review and a squash merge</title>
  <g fill="none" stroke="currentColor" stroke-width="1.5">
    <rect x="10" y="40" width="120" height="50" rx="6"/>
    <rect x="165" y="40" width="120" height="50" rx="6"/>
    <rect x="320" y="40" width="120" height="50" rx="6"/>
    <rect x="475" y="40" width="110" height="50" rx="6"/>
    <rect x="610" y="40" width="100" height="50" rx="6"/>
    <path d="M130 65 H165 M285 65 H320 M440 65 H475 M585 65 H610"/>
  </g>
  <g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
    <text x="70" y="69">PM brief</text>
    <text x="225" y="62">Worker builds</text>
    <text x="225" y="78">in a worktree</text>
    <text x="380" y="62">Pull request</text>
    <text x="380" y="78">to step branch</text>
    <text x="530" y="62">PM reviews</text>
    <text x="530" y="78">and checks</text>
    <text x="660" y="62">Squash</text>
    <text x="660" y="78">merge</text>
    <text x="360" y="130">When every item is merged: one pull request from the step branch to main, for the owner.</text>
  </g>
</svg>

1. **Branches.** Each build step has its own branch, created from `main` (for example `setup-ux`, `mcp-server`, `docs-site`). Each item gets a branch named `<step>-<number>-<name>`, for example `docs-site-248-files-maint`. Never a slash after the step name, because git cannot hold both `cli` and `cli/29`.
2. **Worktree.** Each worker works in its own git worktree, a separate folder on disk tied to the same repository, so several workers do not step on each other.
3. **Brief.** The PM writes down the item, the plan criteria it covers, the files the item owns and the limits. Items that share a file run one after the other.
4. **Build.** The worker writes tests from the criteria, confirms they fail, implements, and runs only its own tests plus ruff and pyright. It reviews its own diff. See [Testing](/maintainers/testing/) and [Mutation testing](/maintainers/mutation-testing/).
5. **Pull request.** The worker commits with a plain-English message (no ids, no library names, no co-author line) and opens a pull request into the step branch. The body lists criteria covered, test counts, the mutation result with accepted survivors, and the files changed.
6. **Review.** The PM reads the diff, runs the suite and checks, confirms every criterion has a test that can fail, and that the invariants hold and the code is minimal. It asks for changes or squash-merges. One item is one commit.
7. **Step pull request.** When every item is merged and tests, ruff, pyright and the license check pass, the PM opens one pull request from the step branch into `main`. The owner reviews and merges it. The full test suite runs once per step branch, not per item.

## The state files

A new session must be able to resume, so state is written down:

- `docs/PLAN.md`: what and why, with numbered acceptance criteria.
- `docs/TODO.md`: open work, one numbered item each.
- `docs/DECISIONS.md`: one line per decision, with the reason. A replaced decision is marked superseded. See [Decision log](/maintainers/decision-log/).
- `docs/STATE.md` and the `docs/STATE-<step>.md` files: where each step branch is, and a resume checklist.
- `docs/TRACKER.md`: a plain snapshot for the owner.

Only the PM edits these. Workers hand their facts back in the pull request.

## What always goes to the owner

A new package, a new network host or credential, deleting data, anything touching `main`, the hooks, settings or CLAUDE.md, a license change, weakening an invariant, spending provider credit past the agreed budget, and any change to an existing test that loosens what it checks. The PM may approve only an exact-list update that a plan criterion requires, and records it.

## Limits by machine and usage

Up to 15 agents may run at once across all PMs, in waves of 4 to 6 items per step. The development Mac has 8 GB of memory, so in practice PMs run one worker and one mutation run at a time. On a usage limit the PM stops starting work, writes its state file and resumes later.

## The guard hook

`.claude/hooks/guard.py` enforces the git rules for agents: no commit, merge or push on `main`, no force pushes, no deleting remote branches, no pushing secrets, and only a short list of `gh` commands. It is a guardrail for an honest agent. The real wall is GitHub's branch protection on `main`.

## Next

Continue with [Release](/maintainers/release/).
