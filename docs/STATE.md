# State

Where each step branch is, so a new session can resume. The PM updates this after every merged item
and every wave. One line per item; the TODO list (`docs/TODO.md`) stays the list of record.

## Steps in flight

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `cli` | main session | 1 | none | 30 (`cli-30-project-notes`), 31 second part, invalid JSON (`cli-31-bad-arguments`), 34 (`cli-34-shell-asks-by-tier`) | 35 after 34 is merged | 32, 36, 23, 24, 26 not started (they need the user) |

Merged in wave 1: 29 (PR #4), 33 (PR #3), 31 first part (PR #5: reply limit, cut-off replies).

## Resume checklist

1. `git status`, then `git log --oneline -5` on the step branch.
2. `gh pr list --base <step branch>` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Read the table above, then `docs/TODO.md` for the next unticked items.
