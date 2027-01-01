---
title: "Add a CLI command"
description: "Where a new agentos command is declared, dispatched, explained and tested, so help, typo hints and the catalogue all pick it up."
---

The `agentos` command is a table of commands plus one dispatch function. Adding a command means adding a row to the table and a branch to the dispatch, then writing tests. Help, the typo suggestion, the catalogue the agent reads, and this site's command reference all come from the table, so you write the words once. If the command will also be typed inside the chat, see the note on slash commands at the end.

## The two places

| What | Where |
|---|---|
| The table: one `CliCommand` row per command, with its name, usage line, one-line text and an example | `CLI_COMMANDS` in `src/agentos/cli/usage.py` |
| The dispatch: a `match` on the argument list that calls the code | `main` in `src/agentos/cli/commands.py` |

Look at the `stop` row in the table and its branch (`case ["stop"]: return stop_server(env)`) for the smallest example, and `debug` (`agentos debug export ...`) for one with options.

## Steps

1. **Write the criteria and tests first.** The criteria go in `docs/PLAN.md`. See [Testing](/maintainers/testing/). Tests for commands live in `tests/cli/` (for example `test_help.py`, `test_commands.py`, `test_argument_errors.py`).
2. **Write the behaviour** in its own module under `src/agentos/cli/`, as a function that takes the environment object `env` (its `out` and `err` print, so tests can capture them) and returns an exit code. Keep the command module thin: the real work belongs in `core`, `store` or `tools`.
3. **Add the row** to `CLI_COMMANDS`. The usage text starts with `agentos NAME`. The example must be a line that works.
4. **Describe its shape** in `usage.py`: the words that follow the name go in `_SUBCOMMANDS`, and options go in `_OPTIONS` (which take a value, which stand alone). These tables drive the "wrong arguments" message, so a typo gets a specific error and the usage line, never a crash.
5. **Add the branch** in `main` in `commands.py`. Match the words exactly. A known command with wrong words falls to the branch that raises `UsageError`. Exit codes: 0 done, 1 failed, 2 wrong use.
6. **Mark it a wizard** (`wizard=True`) if it asks questions step by step.
7. **Catalogue and docs.** A test (`tests/cli/test_catalogue.py`) requires every CLI command to be in the catalogue, which is built from the same table. Add a page in `docs/features/` if it is a feature users will look for.
8. **Casing.** Commands and flags match in any letter case. Your branch gets that for free if you add it to the table and use the normal dispatch.

## Rules your command must follow

- **No action without a user command.** The command is the user's; it is their authority. If it changes something risky, it asks first, and anything changing settings goes through `SettingsService` so it is audited.
- **Audit it.** Every action that changes state is written to the audit log with who did it. Look at how `src/agentos/cli/devices.py` opens the audit log beside the device store.
- **Secrets.** Never print a key. Never accept one as an argument on the command line (it lands in shell history); ask through a hidden input.
- **Text that reaches a terminal** must be escaped with `escape_for_display`, as in `src/agentos/cli/configcmd.py`.
- **Help must stay true.** The docs site checks that every `agentos` command shown in a code block exists. Keep examples real.

## Tests to write

- `agentos NAME --help` shows only your rows and an example.
- Wrong arguments give a specific message and exit 2, never a traceback.
- The command does the work and exits 0, and a failure exits non-zero with a plain message.
- A security-relevant command (anything touching keys, devices, folders or uninstall) gets a mutation run on its functions. See [Mutation testing](/maintainers/mutation-testing/).

## A slash command in chat

Commands typed inside the terminal chat (`/folders`, `/skills`) are listed in `src/agentos/cli/slash.py` and handled in `src/agentos/cli/app.py`. The chat screens are covered by the final mutation sweep, not per item.

## Next

Continue with [Add an eval](/maintainers/add-an-eval/).
