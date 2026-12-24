# Shell
**What:** the agent runs commands inside a sandbox (srt). Never outside it.

**Use**
- On by default (`[shell] enabled`). Needs Node for the sandbox runner.
- Read-only commands (`ls`, `grep`, `git status`) run without asking.
- Commands that change files or run project code (`pytest`) ask once; then the chat offers to trust them (`[shell] trusted`).
- Network, destructive (`rm`, `sudo`) and unclear commands always ask. Forbidden ones are refused.
- Wiping the disk or the home folder (`rm -r` of `/` or `~`) and `shutdown`, `reboot`, `halt` and `poweroff` are refused, never asked.
- A command reaching a new host stops and asks for that host, that command only.

**Consequences**
- Writes only in allowed folders. No network except `allowed_domains`.
- Only a scrubbed environment: no keys.
- Trusting a command never covers network or destructive ones.
- A command killed after `timeout_secs` (60).
