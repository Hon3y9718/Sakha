# Approvals
**What:** the permission gate. Risky actions stop and ask you.

**Use**
- A dialog shows the exact action, escaped, and the reason. Answer with the keys it shows.
- You can add a reason to a "no"; the agent sees it.
- Several requests queue and open one at a time.

**Consequences**
- Only you can approve. No tool, model, skill or sub-agent can.
- Always asks: overwrite, `edit_file`, `delete_file`, shell commands that change things or use the network.
- Every question and answer is audited.
