# State

**2027-01-02:** wave 1 and the release are done; all step PMs are finished. The current list is the last block of `docs/TODO.md` ("After the v0.0.1 tag") and `docs/handoff/handoff.md`. The table below is from 2026-12-26 and is history.

Where each step branch is, so a new session can resume. The PM updates this after every merged item
and every wave. One line per item; the TODO list (`docs/TODO.md`) stays the list of record.

## Steps in flight

| Step branch | PM | Wave | Items in review | Items running | Next up | Waiting on the user |
|---|---|---|---|---|---|---|
| `config` | config PM | done for now | none | none | 150 (after 112), 153 (after the web redesign) | the PR from `config` into `main`; see `docs/STATE-config.md` |
| `cli` | pm | done | PR #2 ready for the user (2026-12-24) | none | the user reviews and merges PR #2 into main | PR #2; the CLAUDE.md lines for item 26 |
| `orders` | pm | done | none | none | the owner reviews PR #128 into `main` | PR #128 (details in `docs/STATE-orders.md`) |
| `ci-main` | pm | done | PR #108 for the user (2026-12-24): items 42 and 155 | none | a green Ubuntu run, then the user merges #108, creates the `release` environment and pushes `v0.0.0.1` | PR #108; the `release` environment; branch protection; item 43 still unapproved |
| `connectors` | pm | Part A merged (#155) | none | none | bug 163 (`npx` start offline), then rerun live 118 | Parts B and C; see `docs/STATE-connectors.md` for live 118 |
| `connectors-b` | pm | 1 | none | 143, 145 | 144a, 146, then 144b, 174 | `calendar-ical` host; live 147 (OAuth app and yes) |
| `evals-95-recordings` | pm | done | the first recordings and saved result, PR for the user (2026-12-24) | none | the user merges it into main | that PR; the CLAUDE.md Layout and Commands lines for evals |
| `cli-help` | pm | done | none | none | merged into main 2026-12-25 | 170 (#152) and 171 (#154) merged; item 172 handled by `setup-ux` (174) |
| `setup-ux` | setup-ux PM | built 2026-12-31, PR into `main` for the owner | none | none | the owner reviews the PR from `setup-ux` into `main` | that PR. Merged here: 173-176, 180-183, 186-191, 200, 201, evals re-recorded, tests for the chat-tools survivors, token settings fix. Mutation: #180, #190, #196 and the chat tools were run and left only wording, colour and equivalent survivors; the onboarding screen's choice logic was run once, its remaining survivors got tests that were checked by hand, but that module was not run a second time; #189 and the token settings fix were not mutation run (glue and a one-line change with a test that fails without it). Later PR: 177-179, 184, 185. Follow-ups: config writes can drop an edit made between read and write (`store/configfile.py replace_config`); `uninstall` accepts any SAKHA_HOME folder holding a config.toml. |
| `headless` | pm | done in code | none | none | the owner reviews the `headless` pull request into `main`; then 58, 76, 94 on the owner's VPS | that PR; the VPS (details in `docs/STATE-headless.md`) |
| `mcp-server` | mcp-server PM | wave 1 | none | 79, 116 | 117, 153, 134 | live 120 needs the owner's yes; see `docs/STATE-mcp-server.md` |

Merged in wave 1: 29 (PR #4), 33 (PR #3), 31 (PRs #5, #6), 34 (PR #7), 30 (PR #8), 35 (PR #12), 41 (guard), 38 and 40 (PR #16), 37 (PR #26), 39 (PR #29), 23b (PR #52), live 36 and 32 passed, 40b (PR #62); chat extras via #56. Full pass 2026-12-24: 2914 tests green.
Steps 3, 4, 5, 7, 8, 9 and 10 are planned and approved (items 44-99, build order at the top of their TODO block); no step branch for them exists yet. Step 2 Part A (the generic MCP client) resumed 2026-12-25 on `connectors`; Google (Part B) and the MCP server (Part C) wait.
The live checks are `tests/cli/test_coding_live.py` on `cli` (run with `-m live`).

## Resume checklist

1. `git status`, then `git log --oneline -5` on the step branch.
2. `gh pr list --base <step branch>` for open item pull requests.
3. `git worktree list` for item worktrees still in use.
4. Read the table above, then `docs/TODO.md` for the next unticked items.

## Web redesign (paused 2026-12-24, owner's order: features first, looks later)

Where it stopped: the plan (PLAN section 18, TODO 155-161) and the mockups are on `web-redesign`; no item worker was started and no product code changed. Done in the mockups (`design/mockups/`): eight themes (Concierge, Command, Studio, Midnight, Clear, Atelier, Grove, Signal), all 384 contrast pairs pass; Inter replaced by eleven self-hosted OFL font families in `src/sakha/web/static/vendor/` (hashed in `vendored.toml`, licence check passes; Inter files kept until the owner approves changing `test_web_22_the_font_is_served_from_this_origin_and_the_style_sheet_uses_it_first`); pill controls outside approvals, light large headings, a Muse-like empty state (one pill box with "+" and a send arrow, quiet chips, footer line); a PLACEHOLDER clay character in six poses (`design/mockups/d/character/`, SVG, about 2.3 KB each) in the empty state, sign-in, sidebar logo, waiting card and error page, never in the approval sheet, with a CSS idle bob that stops under reduced motion.

Queued design input, not started:
1. `docs/design/character-brief.md` (art brief: who it is, no cliches, six poses, expression rules, deliverables PNG/WebP at 512/256/64 plus 2x and an SVG lockup, WebP under 40 KB at 256, licence and source record, naming `character-<pose>-<size>.webp`). Plan: character files live in `static/vendor/character/` so the existing licence check hashes them with no script change.
2. Details panel as an assistant profile (Muse-like): large character with a pencil link to a character picker (bundled options only, plus none; a name field; plain form POST; no image upload), the assistant's name (default "Sakha", per device), "Connected" from server health, tabs Activity / Safety / Audit / Devices (pure CSS radios), each a read-only summary linking to its page.
3. An icon-rail variant of the sidebar (icons with `title` and `aria-label`, a "Chats" pill that opens the full sidebar), chosen per device; settings then hold theme, mode, layout, assistant name and character.
4. Quick-answer buttons (dashed, full width) for ordinary assistant questions only, never approvals. No microphone in the browser composer (invariants 6 and 7; browser speech goes to a cloud service).
5. Prototype states to cover in the build: approval answered, approved, refused; task cancelled, failed, connection lost; device revoke; errors not found, forbidden, session ended, server error; account page.
6. Then resume items 155-161 with the briefs updated for all of the above.
