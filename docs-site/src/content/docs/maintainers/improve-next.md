---
title: "Improve next"
description: "A ranked list of what to improve, safety and data loss first, each with why, the risk and the file to open first."
---

This is the maintainer's suggestion for what to work on, in order of value. Safety and data loss come first, because Sakha acts for you. Then come the things that get in the way of daily use, then polish. Each item gives the reason, the risk of changing it, and a file to start in. It is judgement, not a promise: check [Known issues](/maintainers/known-issues/) and the to-do list for the current state. Follow the rules in [Testing](/maintainers/testing/): write the failing test first.

## 1. Safety and data loss

| # | Improve | Why | Risk | Start in |
|---|---|---|---|---|
| 1 | Make the audit failure after a client task a clear result | The action ran but the caller sees a server error, so a client may retry a task that already happened. | Low. Touches the MCP routes, which are security-critical: mutation test it. | `src/agentos/server/mcp.py` |
| 2 | Stop `replace_config` losing a concurrent edit | A second writer between read and write silently drops a change to your settings. | Medium. Every settings channel uses this one writer. | `src/agentos/store/configfile.py` |
| 3 | Make `uninstall` sure the folder is Sakha's | Any folder that holds a `config.toml` is accepted. Deleting the wrong folder is the worst data loss here. | Low. It already asks first. Add a marker file check. | `src/agentos/cli/uninstall.py` (`_check_home`) |
| 4 | Decide the fate of `keys.env` | Docs and code disagree about where server keys live. A key file that is half wired is a trap. Either wire it in with mode 600 and tests, or remove it. | Medium. Touches secrets, so mutation test it. | `src/agentos/cli/startup.py`, `src/agentos/cli/secrets.py` |
| 5 | Check the shell sandbox on a real Linux install | If the runner sits under the home folder, the shell tool fails closed on Linux. Safe, but broken. | Medium. Install layout change. | `src/agentos/tools/runner.py`, `scripts/stage_runner.py` |

## 2. Daily use

| # | Improve | Why | Risk | Start in |
|---|---|---|---|---|
| 6 | Run standing orders on the server | Orders run only inside the terminal chat. The headless server is the main place you would want them: nightly jobs with no screen open. The design doc already promises it. A fix is in pull request 283, not merged yet. | Medium. Must keep invariants 1 and 2: orders may not bypass approval, and unanswered approvals are denied. | `src/agentos/server/app.py`, `src/agentos/cli/scheduler.py` |
| 7 | Finish the install path | Until the rename and the first tag, new users cannot install with one line. | Medium. The rename touches nearly every file. | `docs/STATE-install-channels.md` |
| 8 | Live-check the MCP server and Google | Both are built and tested against stand-ins but have never run against the real thing. | Low, but costs provider credit, so needs the owner's yes. | `docs/TODO.md`, items 120 and 147 |
| 9 | Run the server on a real VPS end to end | The deploy guide and service file are written but never used on a host. | Medium. Needs a host. | `docs/deploy/QUICKSTART.md` |
| 10 | The phone app | Approvals on the go is a main promise. Browser approvals work today. | High effort. New language and packages that need the owner's yes. | `docs/design/mobile.md` |

## 3. Polish

| # | Improve | Why | Risk | Start in |
|---|---|---|---|---|
| 11 | Trim the long terminal app file | `src/agentos/cli/app.py` handles many screens and commands in one place, which makes changes slow to review. | Low to medium. Screens are only covered by the final sweep. | `src/agentos/cli/app.py` |
| 12 | Keep the catalogue and the docs in step | The catalogue the agent reads, the feature pages and this site can drift. | Low. | `src/agentos/cli/catalogue.py`, `docs/features/` |
| 13 | More eval cases for injection and cost | There are only two or three cases per category, and recordings exist for one model. | Low. Recording costs a few cents. | `evals/cases/` |
| 14 | A friendly "explain this denial" message | When the gate refuses, the reason should say what to change. | Low. | `src/agentos/core/gate.py` |

## How to pick

1. Anything in group 1 beats everything else. Security bugs get a failing test first, then a fix.
2. If you want Sakha to be useful soon, do 6, then 7.
3. Ask what breaks if the change is wrong, and whether the tests would notice. If not, start by adding the missing test.
4. Small items first. One pull request is one item, in the flow in [PM and worker workflow](/maintainers/pm-worker-workflow/).

## Next

Continue with [Evals](/maintainers/evals/).
