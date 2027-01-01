---
title: "Add a connector"
description: "How outside tool servers are added, and what to build and test when you add support for a new kind of connector."
---

A connector is a source of tools that Sakha does not ship itself. In v1 this means any MCP server (the standard way for programs to offer tools to an agent), plus Google's own servers for Gmail, Drive and Calendar. Most of the time you do not write code to add one. You add configuration. This page covers both: adding a server as a user or tester, and the steps when you change how connectors work. The design is in `docs/design/mcp.md`; read it before you change anything here.

## The rule for Google

Google Workspace is reached only through Google's MCP servers. Sakha never calls Workspace REST APIs, and there is no fallback. If you want a new Google capability, it must come from a Google MCP server. This is in CLAUDE.md and in the design doc, so a change that breaks it will be rejected.

## Adding a server (no code)

1. Run `agentos connectors add NAME ...`. It shows in plain words what will run, which folders and hosts it gets and which secrets it needs, and it asks you first. The options are `--url`, `--host`, `--read`, `--write`, `--secret` and `--timeout`. See [Add any MCP server](/recipes/add-any-mcp-server/).
2. A stdio server runs only inside the sandbox, with a scrubbed environment plus its own secrets. It may write only to its own state folder and the folders you list. Network goes only to its listed hosts.
3. A launcher such as `npx` needs an exact version. It is fetched once at add time, then runs offline.
4. The server's tools appear as `<server>__<tool>`. A new or changed tool stays off until you confirm it. Unknown servers ask on every call, and tool names that read as send, delete, pay, share or credentials always ask.

The settings live in `[connectors.mcp.<name>]` in `config.toml`. The shape is `McpServerConfig` in `src/agentos/core/config.py`: `command` or `url`, `enabled`, `hosts`, `read`, `write`, `secrets`, `timeout_secs`, `trusted_tools`, and for Google `oauth` and `scopes`.

## Changing how connectors work

Where to work, by job:

| Job | Start in |
|---|---|
| The names, launcher pinning, caps and risk rules | `src/agentos/core/connectors.py` |
| MCP messages (JSON-RPC lines and bodies) | `src/agentos/core/mcp.py` |
| What a server may ask the user | `src/agentos/core/elicitation.py` |
| The client, over stdio or https | `src/agentos/tools/mcpclient.py`, `src/agentos/tools/mcp_http.py` |
| Starting, reviewing and stopping servers, and the state folder | `src/agentos/tools/mcpservers.py` |
| How one outside tool looks to the agent and the gate | `src/agentos/tools/mcp.py` |
| Google's tool table and sign-in | `src/agentos/core/google.py`, `src/agentos/tools/googleauth.py` |
| Confirmed tool fingerprints | `src/agentos/store/connectors.py` |
| The `agentos connectors` command | `src/agentos/cli/connectors.py` |

## Steps when you add behaviour

1. Write the criteria in `docs/PLAN.md` first, and the tests from them.
2. Use a recorded stand-in server rather than a real one. `tests/fixtures/mcp/stand_in/` holds small scripted servers (crash, hang, oversized output and more) driven by `stand_in_server.py`, and `tests/fixtures/mcp/` holds one message per file.
3. Test the invariants through the real permission gate, in the style of `tests/tools/test_mcp_invariants.py`: unknown tools ask, a claim such as "read only" never lowers a risk, server text never approves anything, no delete-class tool is ever offered, and secrets never leak.
4. Keep secrets out of config, prompts, logs and the audit log. They go through the secret store and the redactor.
5. Output from a server is untrusted: text only, capped, escaped and redacted.
6. Refuse what a server must never do: `sampling` and `roots` requests are refused and audited, and a server can never approve or confirm a tool.
7. Change `docs/design/mcp.md` if a decision changed.
8. The connector code is security-critical. Mutation test the functions you changed. See [Mutation testing](/maintainers/mutation-testing/).

For how connectors fit the whole system, read [Connectors and MCP](/architecture/connectors-and-mcp/).

## Next

Continue with [Add a setting](/maintainers/add-a-setting/).
