# Future additions

Ideas that are written down and thought through but are **not approved, not planned into a build
step, and not in `docs/PLAN.md` or `docs/TODO.md`**. Nothing here changes the current build order
or the hard invariants in `CLAUDE.md`. When the owner decides to build one, its criteria move into
`docs/PLAN.md`, its items into `docs/TODO.md`, and the decision into `docs/DECISIONS.md`.

| Document | What it is | Status |
|---|---|---|
| `hosted-accounts.md` | A hosted AgentOS: accounts (Google, email), devices linked to an account, our server runs the agent, local terminals can join | Idea, written 2026-12-25 |
| `hosted-accounts-spike.md` | The first step of the hosted idea: a throwaway two-account test of isolation, cost and the device login flow | Idea, to be done after v1, written 2026-12-25 |

Rules for this folder:
- One document per idea, with a status line at the top and the open decisions listed.
- Plain language first, then the details a PM needs to turn it into criteria.
- Never put secrets, keys, account names or personal data in these files.
