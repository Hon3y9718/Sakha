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

## Using it

```
uv run agentos                                           # the chat (needs a terminal)
uv run agentos run "what files are in my work folder?"   # one task; the reply goes to standard output
echo "summarise this" | uv run agentos run -             # the request from standard input
uv run agentos tasks [--limit N]                         # recent tasks
uv run agentos audit <task-id>                           # everything that happened in one task
uv run agentos logs [--task ID] [--level LEVEL] [--limit N]   # what was logged (newest last)
uv run agentos keys                                      # add an API key
```

In the chat, `/help` lists the commands and keys: `/status`, `/tasks`, `/audit`, `/keys`, `/clear`, `/model`, `/exit`. `/model` opens a picker for the provider and model, or take `/model provider:name`; a new provider asks first (its host is named), asks for its key if it has none, and then asks whether to keep it as the default. Enter sends; `\` then Enter or Ctrl+J adds a line; Esc interrupts a running task; Ctrl+C twice or Ctrl+D twice leaves. What you send is kept in a private history per folder, so Up brings it back. Do not paste API keys into the chat; use `/keys`.

`run` cannot ask you anything, so a step that needs your approval is refused and the reply says
so; the chat (coming next) is where you approve things. The exit code is 0 for success, 1 for a
failed task, 2 for a usage or settings problem and 130 if you pressed Ctrl-C. Everything
AgentOS prints that came from outside (replies, tool output, task text) has hidden and control
characters written out, so nothing can draw on your terminal.

Logging: AgentOS keeps a log of what each task did (which steps ran, which model and tool calls, how long
they took, how each ended) in the `logs` table of `agentos.db`, next to the audit log. The log holds
no task text, model text or tool output (the audit log has those), every row is checked for your keys
before it is written, and rows older than 30 days (or beyond the newest 200,000) are deleted at
startup. Set `AGENTOS_LOG` to `debug`, `info` (the default), `warning`, `error` or `critical` to
change how much is kept. Read it with `agentos logs` or `/logs` in the chat. If the log cannot be
written you are told once and nothing else changes.

Your files live in `~/.agentos` (or `$AGENTOS_HOME`): `config.toml` and `agentos.db`, readable
only by you. AgentOS warns at startup if they are not.

## Configuration (`config.toml`)

AgentOS reads one settings file, `~/.agentos/config.toml`. It holds **settings only, never
secrets**: a value that looks like an API key (`sk-...`, `gsk_...`, `AIza...`) is rejected.
Unknown or misspelled keys are errors, so a typo can never silently turn a safety setting
off. The first time you run `agentos` with no file, it asks which provider, which model and
which folder the agent may use, and writes the file for you (readable only by you).

Only `model` is required. Everything else has a safe default.

```toml
model = "anthropic:claude-sonnet-5-5"   # provider:model (required)
mode = "production"                     # or "development": only development reads a .env file
max_steps = 20                          # model calls one task may make, 1 to 100
max_output_tokens = 4096                # longest model reply, 1 to 32768

[secrets]                               # which variable holds each provider's key (names only)
anthropic = "ANTHROPIC_API_KEY"

[files]
allowed = ["~/agentos-work"]            # folders the file tools may use; none by default
max_read_bytes = 262144                 # most one read_file returns, 1 to 4194304

[shell]
enabled = true                          # false turns the shell tool off
timeout_secs = 60                       # a command is killed after this long, 1 to 3600
domain_approval_timeout_secs = 120      # how long to wait for you to answer about a blocked address, 1 to 600
output_cap_bytes = 16384                # most command output shown to the model, 1 to 1048576
allowed_domains = []                    # network is off; add "example.com", "*.example.com" or "host:443"
path = "~/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"   # PATH inside the sandbox
read_only = ["~/.cargo/bin", "~/.rustup"]   # extra folders commands may read but not change

[policy]
always_risky = []                       # tools that always ask first, even if normally safe
trusted_external = []                   # outside (MCP) servers whose own risk claims you trust
```

| Setting | What it does | Default |
|---|---|---|
| `model` | The model to use, as `provider:model`. Providers: `anthropic`, `gemini`, `openai`, `together`, `groq`, `deepseek`, `qwen`, `deepinfra`, `ollama`. | required |
| `mode` | `production` or `development`. Only `development` reads a `.env` file for API keys; production never opens one. | production |
| `max_steps` | Stops a task that keeps calling the model or tools without finishing. | 20 |
| `max_output_tokens` | The longest reply one model call may give. A larger value lets the agent write a long file in one go but can cost more per call. A reply cut off at this length ends the task with a note saying so. | 4096 |
| `[secrets]` | Maps a provider to the name of the variable (capital letters, digits, `_`) that holds its key. | `<PROVIDER>_API_KEY` |
| `[files] allowed` | The only folders the file tools and the shell can use. With none, every file request is refused. `~` means your home folder. | none |
| `[files] max_read_bytes` | A larger file is refused instead of being sent to the model, which keeps cost down. | 262144 |
| `[shell] enabled` | Turns the shell tool off entirely. It is also left off, with a notice, if the sandbox cannot start. | true |
| `[shell] timeout_secs` | How long one shell command may run. | 60 |
| `[shell] output_cap_bytes` | How much of a command's output the model sees (the audit log keeps up to 1 MiB). | 16384 |
| `[shell] allowed_domains` | Hosts a shell command may reach without asking. Anything else asks you (see below), and with no one to ask, is refused. | none |
| `[shell] domain_approval_timeout_secs` | How long a question about a blocked address waits for your answer before it counts as no. | 120 |
| `[shell] path` | The `PATH` commands get; the rest of your environment is never passed. | see above |
| `[shell] read_only` | Folders outside your allowed folders that commands may read. | see above |
| `[policy] always_risky` | Tool names that need your approval on every call. | none |
| `[policy] trusted_external` | Outside servers whose tools are judged like built-in ones. | none |

### API keys

Keys never go in `config.toml`. AgentOS looks for a key by name (for example
`ANTHROPIC_API_KEY`) in this order and uses the first that has it:

1. the process environment (`export ANTHROPIC_API_KEY=...`);
2. in `development` mode only, the `.env` file in the folder you run `agentos` from (plain
   `NAME=value` lines; nothing else in the file is read or exported);
3. the system keychain: the macOS Keychain, Windows Credential Locker, or the Linux Secret
   Service, through the `keyring` package.

If none has it, AgentOS asks which provider the key is for and takes the key with hidden input,
without calling any model. It saves the key in the keychain; on a machine with no keychain (a
server) it uses the key for that run only and shows how to set the environment variable to keep
it. You can run that prompt on its own with `uv run agentos keys`. A key you type
is never printed, logged or saved in a plain file by AgentOS.

The shell tool asks for your approval before every command whatever these settings say, and
the file tools never touch `.env`, `.ssh`, `.git/config`, keychain files or `~/.agentos`,
whatever `allowed` says.

### Blocked network addresses

A shell command has no network except the hosts in `allowed_domains`. When a command tries another
host, the chat stops and asks you, showing the exact `host:port` (addresses on your own machine or network are never asked about: the sandbox refuses them outright). Yes allows it for that one command only; the command's own time
limit stands still while you decide. Each host is asked about once per command, at most five hosts
per command, and no answer in time counts as no. After the task, the chat can offer to add an
approved host to `allowed_domains` for good (never an address on your own machine or network, and
never a wildcard); that is the only way AgentOS changes your config, it happens only from your
keyboard, your comments in the file are kept, and the change is recorded in the audit log.
`agentos run` has no one to ask, so blocked hosts stay refused there.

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

Open source under the [Apache License 2.0](LICENSE).
