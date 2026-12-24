# One-shot tasks
**What:** run a single task without the chat.

**Use**
- `agentos run "what files are in my work folder?"`
- `echo "summarise this" | agentos run -`
- Exit code: 0 done, 1 task failed, 2 bad settings, 130 Ctrl+C.

**Consequences**
- No one can answer questions, so any step needing approval is refused and the reply says so.
- Blocked network hosts stay refused.
