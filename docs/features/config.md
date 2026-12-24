# Config
**What:** `~/.agentos/config.toml` (or `$AGENTOS_HOME`). Settings only, never secrets.

**Use**
- Key settings: `model`, `max_steps` (20), `max_output_tokens` (4096, up to 32768), `[files] allowed`, `[shell] ...`, `[policy] always_risky`.
- With no file, AgentOS starts on defaults and writes nothing.

**Consequences**
- A typo or unknown key is an error, so a safety setting cannot silently turn off.
- A larger `max_output_tokens` lets one reply be longer but can cost more. A reply cut off at the limit ends the task with a note.
- AgentOS edits the file only from your keyboard (trusted commands, allowed hosts, default model), keeps your comments, and audits it.
