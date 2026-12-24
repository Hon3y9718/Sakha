# Skills (arrives with the chat extras, PR #56)
**What:** a skill is a folder with a `SKILL.md`: instructions for a routine you repeat. Both you and the agent can use it.

**Use**
- Install: `/skills install <folder or .zip>`, or a GitHub, GitLab or `https` `.zip` address, or a `.git` address.
- A review screen shows every file, the hash and the whole text. Default answer is No.
- Run it: `/<skill-name> your prompt`.
- Manage: `/skills` lists them. `enable`, `disable`, `update`, `review` (approve a changed or unreviewed one), `remove` (to the Trash).
- The agent may load an enabled skill itself (`use_skill`). `/skills use a b` limits it to those for the session, `/skills reset` ends that.
- The agent can only propose a draft (`propose_skill`). `/skills drafts` lists them, `/skills drafts <name>` opens the review, `/skills drafts remove <name>` discards one.

**Consequences**
- Installing from the web names each host first and asks. Pinned to an exact commit or content hash. Nothing updates by itself.
- A skill is text the model follows. It never widens permissions: every action still asks as usual. It cannot approve.
- Changed files turn a skill into "needs review" and it is not offered.
- Each skill adds tokens to every request. The chat warns above 10 enabled.
- Installs, updates, removals and downloads are audited.
