# Chat
**What:** a chat with the agent in your terminal.

**Use**
- `uv run agentos` starts it. No setup needed: it uses `openai:gpt-4.1-mini` and asks for a key if missing.
- Enter sends. `\` then Enter, or Ctrl+J, adds a line. Up brings back earlier messages (kept per folder).
- Esc stops a running task. Ctrl+C twice or Ctrl+D twice leaves.
- `/help` lists commands: `/status` `/tasks` `/audit` `/logs` `/keys` `/model` `/clear` `/exit`.

**Consequences**
- Risky steps stop and ask you. Nothing runs unseen.
- Text from outside (replies, tool output) is shown with hidden characters written out.
- Never paste keys into the chat: use `/keys`.
