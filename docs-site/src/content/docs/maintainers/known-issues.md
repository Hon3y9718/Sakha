---
title: "Known issues"
description: "An honest list of known bugs, gaps and risks, each with where the repository says so."
---

This is what is known to be wrong or missing, collected from the to-do list, the state files and the decision log. It is not a list of every possible bug. Each entry says where the repository records it, so you can check whether it has been fixed since. Security and data-loss items come first. For what to work on, see [Improve next](/maintainers/improve-next/).

## Security and data

| Issue | What happens | Source |
|---|---|---|
| A failed audit write after a client task returns a server error | If the audit log cannot be written after `run_task` or `cancel_task` from an MCP client, the caller gets an error (HTTP 500) although the action ran. The task code audited it. Follow-up 3 of the MCP step review. | `docs/DECISIONS.md`, 2026-12-31 MCP review |
| Config writes can lose an edit | `replace_config` in `src/agentos/store/configfile.py` reads the file, changes it and swaps it in. An edit made by someone else between the read and the write is dropped. | `docs/STATE.md`, `setup-ux` row |
| `agentos uninstall` accepts any folder with a config file | If `AGENTOS_HOME` points at a folder that holds a `config.toml`, uninstall will treat it as Sakha's data and delete it after the typed confirmation. It lists what it will remove first. | `docs/STATE.md`, `setup-ux` row; `_check_home` in `src/agentos/cli/uninstall.py` |
| The `keys.env` fallback is not wired in | A key file exists in the code (`src/agentos/cli/secrets.py`), but the secret store the commands build does not use it. Servers take keys from the environment (the systemd environment file). The first-run and onboarding text says keys go in `keys.env` in the AgentOS home, which is wrong for now. | `src/agentos/cli/startup.py` (`secret_store`), `src/agentos/cli/onboarding.py` |

## Things that do not work yet

- **Standing orders do not run on a server.** The scheduler is started only inside the terminal chat (`OrderScheduler` in `src/agentos/cli/app.py`). The server app in `src/agentos/server/app.py` does not start it, so on a headless server orders do not run by themselves, although `docs/design/deployment.md` says they do. This matters most for the VPS use case. A fix is in pull request 283, not merged yet.
- **No phone app.** The Flutter app is planned (step 10). Pairing, tasks and approvals work from a browser and from the terminal. See [Phone](/devices/phone/).
- **Not tagged.** There is no `v0.0.1` release yet, so the install channels (script, PyPI, Homebrew, npm) are written but unpublished. The package is still named `agentos` while the name reserved on PyPI is `sakha`. See [Release](/maintainers/release/).
- **The shell tool on an installed Linux copy may fail.** The Linux sandbox hides the home folder, and the installed runner lives under it. Not run on Linux yet. Source: `docs/STATE-install-channels.md`.
- **Homebrew formula untested.** The formula was never run against real Homebrew.
- **No live checks yet for some features.** The MCP server (live check 120), Google (live check 147) and the hosted server need the owner's yes, accounts or a host. Source: `docs/TRACKER.md`.
- **Coding-agent delegation** is paused and moved to v2.

## Documents that disagree with the code

- **Google connect command.** `docs/setup/google-oauth.md` says the connect command is not released, but `agentos connect google` exists on `main` (`src/agentos/cli/googlecmd.py`). What still waits is the owner's OAuth client and live check 147.
- **Browser pairing.** `docs/design/web.md` lists pairing from the browser as not in v1, but pairing by typing a code into the pairing page works (the same file describes it further up).
- **The updater.** `docs/deploy/OPS.md` mentions an update service (`agentos-update`) and timer that are not in the repository. Treat those commands as not available.

## Unmerged work

These exist on branches but are not on `main`, so the pages describing them carry an "Arrives with v0.0.1" note:

- folder-access defaults (own workspace, default read places, confirm dialog);
- the rename to `sakha`;
- the Docker install and the public address for the server;
- changing settings over the server and web, and pairing codes from chat;
- the family of agents.

## Gaps in the process

- The development Mac has 8 GB of memory, so work and mutation runs go one at a time.
- "Require branches to be up to date before merging" was not turned on in GitHub when the tracker was written, so two pull requests could break `main` together. Source: `docs/TRACKER.md`.
- Some mutation runs were not done for glue code and screens. Those are left to the final sweep. Source: `docs/STATE.md`.
- A recorded eval goes stale when the prompt or tool list changes, so evals must be re-recorded after the rename.

## Next

Continue with [Improve next](/maintainers/improve-next/).
