# AgentOS

An agent-first personal assistant runtime, written in Python. It has its own intelligence
and tools, and does tasks on your behalf by text, chat or (later) voice, without you opening
a specific app.

**Status: early development (build step 1 of 10).** Nothing is usable yet. The core task and
id types, the model-spec parser, secrets with redaction, and the dependency license checker are built; the permission gate, audit log, model
adapters, tools and chat CLI are next. See [docs/TODO.md](docs/TODO.md).

## What it will do

- Run tasks through agents that use tools, with a permission gate in front of every risky
  action (send, delete, pay, credentials, anything public).
- Connect to Gmail, Google Drive and Google Calendar.
- Run standing orders ("every morning, do X"), still asking before anything risky.
- Control your Mac through a driver (later), and run headless on a Linux server.
- Bring your own model keys: Anthropic, Gemini, or any OpenAI-compatible provider.
- Offer a mobile chat app and an MCP server so other agents can use it.

## Safety rules

These hold for every feature:

1. Agents act only on your command or a standing order you created.
2. Risky actions always need your approval. Standing orders don't bypass this.
3. Every agent action goes to an audit log.
4. Secrets never appear in code, logs, docs or prompts sent to models.
5. Shell commands run only inside a sandbox ([srt](https://github.com/anthropic-experimental/sandbox-runtime)), never unsandboxed.
6. Only you can approve. No API caller or sub-agent can approve for you.

The full list is in [CLAUDE.md](CLAUDE.md).

## Development

Requires [uv](https://docs.astral.sh/uv/) and Python 3.14 (uv installs it from `.python-version`).
Node.js is needed later, only for the shell sandbox runner (`srt-runner/`).

```
uv sync                                    # install
uv run pytest                              # tests
uv run ruff check                          # lint
uv run ruff format --check                 # formatting
uv run pyright                             # strict type check
uv run python scripts/check_licenses.py    # dependency licenses
uv run python scripts/check_keys.py        # are the API keys in .env accepted? (status only)
uv run mutmut run                          # mutation tests (delete mutants/ afterwards)
```

A change is done when tests, ruff, pyright and the license check all pass.

## Layout

```
src/agentos/core/     types, config, permission gate, agent loop (no I/O)
src/agentos/store/    SQLite audit log and task records
src/agentos/models/   model provider adapters
src/agentos/tools/    file tools and the shell tool
src/agentos/cli/      the `agentos` command
srt-runner/           Node runner for the shell sandbox
scripts/              license checker, API key check
tests/                mirrors src/agentos/; fixtures in tests/fixtures/
docs/                 PLAN.md (what and why), TODO.md, DECISIONS.md, design/
```

## Documentation

- [docs/PLAN.md](docs/PLAN.md): step 1 plan with numbered acceptance criteria
- [docs/TODO.md](docs/TODO.md): open work, in order
- [docs/DECISIONS.md](docs/DECISIONS.md): one line per decision, with the reason
- [docs/design/](docs/design): shell sandbox, models, OS control, integrations, deployment, observability

## License

Free for personal and noncommercial use under the
[PolyForm Noncommercial License 1.0.0](LICENSE). For commercial use, contact uk481281@gmail.com.
