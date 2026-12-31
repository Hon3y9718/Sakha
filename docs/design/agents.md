# The family of agents

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence. Full plan and criteria: `docs/PLAN.md` section 26 (FAM). Proposed 2026-12-27, not built.

## Shape
- One root (the main agent, which talks to the user), helpers (one job, then gone) and family members (named, long-lived, idle until woken). Every agent is an ordinary `ToolLoopAgent` with its own gate, audit trail and a narrower-or-equal tool list.
- Core (`core/family.py`, `core/budget.py`, `core/loopguard.py`): types, the budget tree, the loop guard, the slot rule. No I/O. `agentos.family` (supervisor, bus, governor, spawn tools) holds the asyncio code; `store/family.py` holds SQLite tables.

## Rules that never bend
- Authority: an agent exists only under a user command or a standing order (its mandate, copied from its parent, never from model text). Members sleep until woken.
- Cost: one budget tree, root = the daily budget. `lend` slices from the parent, `reserve` the worst case before every model call, `settle` with real usage, roll spend up. No tool, message or parameter raises a limit; limits come from config and the user's own channels.
- Approvals: only the user. Helpers get a forwarding approver; questions name the asking agent. No session approval is inherited.
- Text between agents is untrusted data, wrapped like tool output.
- Coding agents (Claude Code, Codex) stay external, approval every time; helpers do not get that tool by default.

## Not blocking the main agent
Spawn returns an id at once; helpers are asyncio tasks; results are mailbox messages shown to the user as a notice immediately and given to main at its next turn boundary; main's own tool calls are time-limited so heavy work must go to a helper.

## Resources
Slots come from free memory and load (queue the rest, never crash), plus one in-flight limit per provider and shared backoff on 429. Depth and fan-out are held by the budget and a small safety valve, not a fixed small cap.

## Surfaces
Terminal panel and `/agents`, web Agents page, API `/api/agents/*` with the event stream, later mobile. A user message to any agent is a user command.

## Identity and memory
Per agent: `instructions` and `style` after the base prompt (user-set only), and layered memory: working window with tool-result clearing, rolling summary, size-capped notes file (user-editable), searchable archive, one shared family board. Entries carry a source tag; outside text is data. Writes are redacted and audited; upkeep is charged to the budget tree; helpers have no memory. No graph memory for now. See PLAN 26.17 to 26.19.
