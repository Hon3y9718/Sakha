---
title: "The permission gate"
description: "The one function that decides whether a tool call runs, asks first, needs a folder grant, or is refused."
---

The permission gate is the single place that decides what an agent may do. Every tool call, from every entry point, passes through `PermissionGate.decide` in `src/agentos/core/gate.py` before it runs. The gate never runs anything and never asks anyone. It only returns a decision, and the agent loop acts on it.

## The decision order

<svg role="img" viewBox="0 0 420 334" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Gate decision order</title>
<defs><marker id="pg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">unknown tool: Reject</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#pg)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">untrusted outside server: ask</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#pg)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">folder outside grants: NeedsGrant</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#pg)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">tool.assess: Refused, Risky or Safe</text>
<line x1="210.0" y1="214" x2="210.0" y2="234" stroke="currentColor" stroke-width="1.5" marker-end="url(#pg)"/>
<rect x="4" y="236" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">policy.always_risky: ask</text>
<line x1="210.0" y1="272" x2="210.0" y2="292" stroke="currentColor" stroke-width="1.5" marker-end="url(#pg)"/>
<rect x="4" y="294" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="316.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">otherwise: Allow</text>
</svg>

`decide(registry, call)` checks these in order, and the first one that matches wins:

1. **Unknown tool.** The name is not in the registry: `Reject` (rule `unknown_tool`).
2. **Untrusted outside server.** The tool comes from an MCP server that is not in `policy.trusted_external`: `NeedsApproval`. The server's own claim that a tool is harmless is not even read until the user trusts it.
3. **Folder check.** If a grant probe is set and the call names a folder outside every grant, the result is `NeedsGrant`. If the paths cannot be checked, the call is refused.
4. **The tool's own risk.** `tool.assess(args)` returns `Safe`, `Risky` or `Refused`. If it raises, the result is `NeedsApproval` ("risk evaluation failed"). `Refused` becomes `Reject`. `Risky` becomes `NeedsApproval`.
5. **Policy.** A tool named in `policy.always_risky` needs approval.
6. **Otherwise** `Allow`.

Before all of this, the loop rejects a call whose arguments were not valid JSON, so a garbled call never reaches the gate.

## Why it is built this way

- **Unknown means ask.** The default for anything unclear is a question, never a quiet yes. A crash while judging risk asks; it does not allow.
- **One gate, many doors.** The terminal, the web page, a remote device, an MCP client and a standing order all reach tools only through the loop, so there is no second path that skips the check (invariant 2).
- **Each decision says why.** The decision carries a `GateRule` such as `untrusted_server` or `outside_grants`, and the rule is written to the audit log next to the reason.
- **Tools judge their own calls.** Each tool knows its arguments, so it implements `assess`. The shell tool reads the command line with `agentos.core.shellrisk` and gives it a tier; file tools mark overwriting, editing and deleting a file as risky. The gate stays small and generic.
- **Core has no disk.** The gate cannot resolve paths itself. It takes a `GrantProbe`, a small interface that the file layer fills in, so the gate stays testable and free of I/O.

## What happens after the decision

| Decision | What the loop does |
|---|---|
| `Allow` | Runs the tool and writes `tool_called` and `tool_returned`. |
| `NeedsApproval` | Shows the exact action to the user and waits. Approve runs it. Deny or no approver returns an error result to the model. |
| `NeedsGrant` | Asks the user whether to allow the folder (once or kept), then decides again. One question only. |
| `Reject` | Writes `tool_rejected` with the rule and returns the reason to the model. |

The answer can come only from the user's own devices (invariant 8). A timeout is a denial: nothing is ever approved by waiting. See [Approve a risky action](/workflows/approve-risky-action/) for what the user sees.

## Key files

| File | Role |
|---|---|
| `src/agentos/core/gate.py` | The gate and its decision types. |
| `src/agentos/core/tools.py` | `Safe`, `Risky`, `Refused`, the tool protocol and the registry. |
| `src/agentos/core/shellrisk.py` | The shell command reader that assigns a tier from 0 to 5. |
| `src/agentos/core/approval.py` | The `Approver` protocol and the answers. |
| `src/agentos/core/pending.py` | The list of approvals waiting on devices. |
| `tests/core/test_gate.py` | The criteria for the gate, with property tests. |

## Next

Continue with [The audit log](/architecture/audit-log/).
