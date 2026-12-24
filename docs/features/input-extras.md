# Input extras (arrive with the chat extras, PR #56)
**What:** faster input in the chat.

**Use**
- `@` then part of a path, Tab: completes a file in an allowed folder (text only, nothing attached).
- Enter while a task runs queues the message (up to 5). Esc or Ctrl+C on the running task puts them back unsent. `/` commands and `!` lines are not queued.
- Ctrl+O: full transcript with every tool call's input and output. Esc closes.
- `!command`: runs your own command in the sandbox. Then asks if the agent may see the output.
- Ctrl+R: search your history. Enter puts the match in the box.

**Consequences**
- `!` is your approval for normal commands. Forbidden ones are still refused and new hosts still ask.
- `!` output goes to the agent only if you say yes, marked as untrusted.
- Protected names and links never appear in `@` lists.
