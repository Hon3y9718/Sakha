---
title: "Repository layout"
description: "A tour of the repository: which folder holds what, which package may import which, and the test that keeps the core free of input and output."
---

The repository has one Python package, `agentos`, split into layers. Lower layers know nothing about higher ones. That is what keeps the safety rules in one small place that is easy to test. This page lists every top-level folder and every package. For a file-by-file map, read [Code map](/maintainers/code-map/).

## Top level

| Folder or file | What it holds |
|---|---|
| `src/agentos/` | The Python package (below). |
| `tests/` | Tests, mirroring the package: `tests/core/` tests `src/agentos/core/`, and so on. Fixtures are in `tests/fixtures/`. |
| `evals/` | Eval cases, recorded model replies and saved results. See [Evals](/maintainers/evals/). |
| `srt-runner/` | A small Node program that runs shell commands inside the sandbox. It has its own tests (`node --test`). |
| `scripts/` | Developer scripts: the license check, key check, release checks, the mutation target checker. |
| `docs/` | The plan, the to-do list, decisions, state files, design docs and feature pages. |
| `docs-site/` | This website, built with a static site tool. It is not part of the installed program. |
| `npm/` | The small launcher published to npm. It installs the real package with `uv`. |
| `.github/workflows/` | The checks and release jobs that run on GitHub. |
| `pyproject.toml`, `uv.lock` | Package settings, pinned dependencies, and the settings for ruff, pyright, pytest and the mutation tool. |
| `CLAUDE.md` | The rules for the builders: invariants, code style, testing rules, workflow. |

The phone app (`mobile/`) is planned and does not exist in the repository yet.

## The packages, bottom to top

```text
   cli        web        server        evals          (top: user-facing)
      \         |          /              |
       \        |         /               |
        tools   skills   store   models   |           (middle: touch the outside world)
            \     |       |      /        |
                  core                                (bottom: no input or output)
```

| Package | What it does | What it may import |
|---|---|---|
| `core` | Types, config, the permission gate, the agent loop, redaction, settings registry, the scheduler's rules. Frozen data classes and enums. | Only itself and the standard library. |
| `store` | The SQLite audit log, task, device, standing order and log tables; the safe writer for `config.toml`. | `core` |
| `models` | One adapter per model provider, built on plain HTTP. No vendor libraries. | `core` |
| `tools` | File tools, shell tool (through the runner), the tools that talk to outside tool servers, the agent's own tools. | `core`, and a little of `skills`, `store`, `models` |
| `skills` | Reading, checking, installing and listing skills. | `core`, a little of `tools` |
| `evals` | Eval cases, the runner, replay of recorded replies, grading, reports. | `core`, `tools`, a little of `cli` and `models` |
| `server` | The background server: tasks API, events, approvals, the MCP server, metrics. | `core`, `store`, `web` |
| `web` | The browser pages: server-rendered templates and one script. | `core`, `store`, `server`, some of `cli` |
| `cli` | The `agentos` command, the terminal chat, wizards, slash commands. The top of the stack. | everything below |

The CLAUDE.md layout also names `connectors`, `family` and `voice` packages. They do not exist on `main` yet: connector code lives in `tools` and `cli` for now, and voice and the family of agents are planned work. See [Roadmap](/maintainers/roadmap/).

## The rule that matters most: core does no I/O

`agentos.core` never opens a file, a socket, a database or a process, and never imports `store`, `models`, `tools` or `cli`. Why: the permission gate, the agent loop and the redaction rules are the safety story. If they can be run with nothing but plain values, they can be tested completely and fast, and no hidden side effect can slip past them.

A test enforces it. `tests/core/test_architecture.py` runs ruff with a banned-imports list (`src/agentos/core/ruff.toml`) over `core`. It flags imports of network, database, file and process modules, imports of the upper packages, and calls such as `open(...)`. The same test feeds the checker a file that breaks every rule to prove it catches them. Adding one forbidden import to `core` fails the suite.

## Next

Continue with [The invariants](/safety/invariants/).
