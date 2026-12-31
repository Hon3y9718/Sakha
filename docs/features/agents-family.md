# The family of agents (planned, PLAN 26; not built)
**What:** AgentOS can bring in helper agents for big jobs, and keep a few named agents (family members) beside the main one. The main agent stays free to talk to you. Every agent says why it exists and has a budget the code enforces.

**Use**
- Ask for a big job; the main agent starts helpers and tells you. Each shows its reason, state, cost so far and tool calls in the agents panel, the web Agents page and the API.
- `/agents tree`, `/agents why NAME`, `/agents talk NAME` (or `@NAME text`), `/agents pause|resume|stop NAME`, `/agents budget NAME +N`.
- Always-on members: `agentos family add`. They wait idle and cost nothing until you, your command through the main agent, or a standing order gives them work.
- Limits live in `[family]` in the config file, only you change them.

**Consequences**
- A helper's risky step waits for your yes and says which agent asked. Helpers never approve anything.
- A helper stops when its slice of tokens, calls or time is used, and reports what it had. It can never raise its own limit.
- Everything spent counts toward the daily budget. When it is used up, every agent stops.
- Helpers interrupted by a shutdown are not resumed by themselves.

**Identity and memory (planned, PLAN 26.17 and 26.18)**
- Each member and the main agent can have your own `instructions` and `style`, added after the base rules; they cannot change any limit.
- Each keeps a short summary and a notes file you can read and edit, and can look up older work; helpers keep nothing. `agentos memory` lets you view, edit, forget or reset. A shared family board holds people, projects and commitments.
