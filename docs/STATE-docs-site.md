# State: documentation site (PLAN 31, branch `docs-site`)

Paused by the owner on 2026-01-01 to save usage for the v0.0.1 release. Resume after the tag.

## Merged into `docs-site`
- 241 plan (PRs 266, 267), 242 skeleton, sidebar, workflow, npm license check, static tests (PR 269).
- 243 Start here and Get started (271), 244 Networking, Devices, System tour (272), 245 Safety and Troubleshooting (274).
- 246 Architecture and Workflows (278), 247 Usage, Recipes and Operations (279).
- tests/docs_site: 119 pass. The site builds (item 242 ran `npm run build`); the build has not been rerun since the page items.

## PAUSED (not merged)
- 248 Files and folders and Maintainers: branch `docs-site-248-files-maint`, pushed, no PR. All 4 files pages and 14 of the maintainers pages written (decision-log is left to 249). One test fails: DOC-5 finds a 40+ character secret-shaped string somewhere in files/ or maintainers/ (find it with `grep -nE "[A-Za-z0-9+/_-]{40,}"`). Unchecked claims: the roadmap rows for folder access and Google, and the "15 eval cases" count. The 10-claim re-check was not done. The known-issues page must include: standing orders run only in the terminal chat, not on the server (src/agentos/cli/app.py starts the scheduler, src/agentos/server/app.py does not).
- 249 Generated Reference, FAQ, glossary, decision log, changelog: NOT started (branch `docs-site-249-generated` equals `docs-site`). The brief is item 249 in PLAN 31 and DOC-9, DOC-12.
- 250 Fill the "Arrives with v0.0.1" boxes: NOT started; waits for Docker, public URL, rename, folder-access and settings-over-server to merge.

## Before the step PR into `main`
Whole suite, ruff check --no-cache, ruff format --check, pyright, license check, a read-only reviewer on the diff that checks 15 claims against the code, then ONE PR into `main` for the owner. The first live version needs only the priority sections (Start here, Get started, clients, Networking, Safety, Troubleshooting, Architecture, Workflows), which are merged.

## Facts found wrong in other docs (fix on main)
- `docs/design/deployment.md` says orders run in the server process; the code runs them only in the terminal chat.
- `keys.env` in the data folder (src/agentos/cli/secrets.py, onboarding text) is not wired into the secret store; servers use the systemd environment file (`/etc/agentos/keys.env`).
- `docs/setup/google-oauth.md` says "after the connect command is released" but `agentos connect google` exists.
- `docs/design/web.md` lists browser pairing as not in v1 but pairing by typed code works.
- `docs/deploy/OPS.md` marks the updater "(after 162)"; it is not in the repo.

## Running
- Dev server: http://127.0.0.1:8001/ from `/Users/umesh/Desktop/AgentOS-wt/docs-site/docs-site` (the coordinator stops it).
