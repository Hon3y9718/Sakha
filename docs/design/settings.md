# Settings: the medium defaults and who may change what

PLAN 20 (SET) and 21 (BGS, SELF). A fresh install works after one question, a provider and its
key. AgentOS then writes `~/.agentos/config.toml` (0600) with every plain setting at the values
below, each with a one-line comment, so the user can read and tweak it.

## Medium defaults

| Setting | Default | Why |
|---|---|---|
| `config_version` | 1 | lets a later AgentOS read an older file |
| `model` | the default model of the first provider whose key is added | names only, no prices |
| `max_steps` | 20 | enough for most tasks, stops a loop early |
| `max_output_tokens` | 4096 | one long answer, bounded cost |
| `server.daily_token_budget` | 500000 | a cap that needs no prices |
| `server.daily_spend_limit_usd` | not set (commented out) | needs both prices of the model |
| `[prices]` | empty (commented example) | AgentOS ships no price table |
| `files.allowed` | none | asked when first needed |
| `shell.enabled` | true, sandbox only, every command asks | |
| `shell.trusted`, `shell.allowed_domains` | none | widening: only the user adds them |
| `orders` | none exist until the user creates one | |
| `server.listen` | 127.0.0.1 | console-only setting |
| `server.start_with_chat` | true | the chat starts the background server |
| risky actions | always ask | not a setting (invariant 2) |

Default model names per provider live in `agentos.core.models.SUGGESTED_MODELS` (the first of
each list).

## Tiers

1. **Plain**: any paired device (console CLI, web, phone) may read and change them; the chat tool
   changes one only after the user approves "change NAME from A to B". Clients may only read.
2. **Secret** (API keys): write-only, entered in a hidden input (never in chat), with a second
   confirmation step; never returned, logged or sent to a model; the audit says only "key set
   for provider X". Stored in the macOS keychain, or `keys.env` (0600) in the AgentOS home where no
   keychain exists.
3. **Widening** (allowed folders, trusted shell rules, allowed domains, connectors, new devices):
   from the web, phone or chat a change is an approval request showing the exact change.

Console-only: `server.listen`, `server.public_url` and `mode`. `server.public_url` (empty by
default) is the `https://` host name a TLS proxy serves the web interface at: it is checked as a
plain lowercase DNS name, makes the web interface accept that host and its `https://` origin,
and marks the session cookie `Secure`; no forwarded header is ever trusted instead. Every change from any channel is audited (who, what,
when, result), secret values left out.

## Applies now or after a restart

Each registry entry says which. The model, keys, budgets and limits apply to the next task; the
listen address, port and tool settings need `agentos stop` and `agentos serve`.

## One code path

`agentos.cli.settingsvc.SettingsService` does every read and change for the CLI, the server API,
the web, `agentos remote config` and the chat tools; each call names its actor for the audit.
- `PROVIDER_PAGES` in `core/models.py` holds each provider's display name and key page; the web first-run page reuses it and `cli/onboarding.py`'s words.
