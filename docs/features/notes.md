# Project notes
**What:** an `AGENTOS.md` file in an allowed folder, given to the agent as notes about the project.

**Use**
- Put it at the top of the folder. First 8 KB, up to 3 folders. `/status` says what loaded.

**Consequences**
- Notes are labelled as notes, not commands.
- They never change what the agent may do: the gate, approvals and sandbox ignore them.
- Known keys are removed from them before they reach the model.
