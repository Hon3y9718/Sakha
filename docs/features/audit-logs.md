# Audit and logs
**What:** a record of what every task did.

**Use**
- `agentos tasks` lists recent tasks. `agentos audit <task-id>` shows everything in one task.
- `agentos logs [--task ID] [--level LEVEL]` shows the log. Same in the chat: `/tasks` `/audit` `/logs`.
- `AGENTOS_LOG=debug|info|warning|error|critical` sets how much is kept.

**Consequences**
- The audit log holds who, what, when, result. The log holds steps and timings, no task or model text.
- Keys are removed before anything is written.
- Logs older than 30 days (or beyond 200,000 rows) are deleted at startup. The audit log is kept.
- Both live in `agentos.db`, readable only by you.
