# State

Where each step branch is, so a new session can resume. The PM updates this after every merged item
and every wave. One line per item; the TODO list (`docs/TODO.md`) stays the list of record.

## Steps in flight

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `cli` | main session | 1 | none | review fixes 37-40 starting | 36 then 32 (live, approved) after fixes 37-39 are merged | 23, 24, 26 and finding 5 (guard hook) need the user |

Merged in wave 1: 29 (PR #4), 33 (PR #3), 31 (PRs #5, #6), 34 (PR #7), 30 (PR #8), 35 (PR #12).

## Resume checklist

1. `git status`, then `git log --oneline -5` on the step branch.
2. `gh pr list --base <step branch>` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Read the table above, then `docs/TODO.md` for the next unticked items.
