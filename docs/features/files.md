# File tools
**What:** the agent reads and changes files in the folders you allow.

**Use**
- Set folders in `config.toml`: `[files] allowed = ["~/work"]`. None allowed means no file access.
- No approval: `list_dir`, `read_file` (whole or by line range), `glob` (find by name), `search` (literal text), `write_file` for a new file.
- Always asks, showing the change: overwrite, `edit_file` (replace exact text), `delete_file` (to the Trash).

**Consequences**
- Never touches `.env`, `.ssh`, `.git/config`, keychain files, `~/.agentos`, or places a later program could run from (`.git/hooks`, `.vscode`, shell startup files).
- Never follows a link out of an allowed folder. Big files are refused (`max_read_bytes`).

**Where the agent may work (proposed, PLAN 25)**
- `~/AgentOS/` is ready for it to read and write with no question, and nothing about folders is asked at the start; Desktop, Documents, Downloads and your media folders are readable by default. For any other folder, say so in chat: AgentOS shows a confirm dialog with the resolved path (read or read and write); your yes adds it at once, your no changes nothing. `agentos folders add PATH` does the same from a terminal.
