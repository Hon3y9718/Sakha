# File tools
**What:** the agent reads and changes files in the folders you allow.

**Use**
- Set folders in `config.toml`: `[files] allowed = ["~/work"]`. None allowed means no file access.
- No approval: `list_dir`, `read_file` (whole or by line range), `glob` (find by name), `search` (literal text), `write_file` for a new file.
- Always asks, showing the change: overwrite, `edit_file` (replace exact text), `delete_file` (to the Trash).

**Consequences**
- Never touches `.env`, `.ssh`, `.git/config`, keychain files, `~/.sakha`, or places a later program could run from (`.git/hooks`, `.vscode`, shell startup files).
- Never follows a link out of an allowed folder. Big files are refused (`max_read_bytes`).

**Where the agent may work**
- `~/Sakha/` is ready for it to read and write with no question, and nothing about folders is asked at the start; Desktop, Documents, Downloads and your media folders are readable by default. For any other folder, say so in chat: Sakha shows a confirm dialog with the resolved path (read or read and write); your yes adds it at once, your no changes nothing. `sakha folders add PATH` does the same from a terminal.
- `sakha folders list` shows where each folder came from (`workspace`, `default`, or `you` with the date). `sakha folders reset` offers the default read folders again; `sakha folders remove PATH` takes one away.
- On a server (`sakha serve`) the default reach is your whole home folder, still without the Sakha folder, `.ssh`, `.gnupg`, cloud keys, `.env*` and shell startup files. Narrow it in `config.toml` with `[access] scope = "workspace"` or a list of folders. Only the file can set it.
