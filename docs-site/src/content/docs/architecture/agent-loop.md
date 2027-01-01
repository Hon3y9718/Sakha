---
title: "The agent loop"
description: "How one agent asks the model, runs tool calls through the gate, and decides when to stop."
---

The agent loop is the small engine that turns a request into a finished task. It asks the model what to do, runs the tools the model names, gives the results back, and repeats until the model answers in plain text. It is `ToolLoopAgent` in `src/agentos/core/agent.py`, and it sits in core, so it does no I/O of its own.

## One task is a bounded loop

<svg role="img" viewBox="0 0 702 52" width="100%" style="max-width:702px" xmlns="http://www.w3.org/2000/svg">
<title>The agent loop</title>
<defs><marker id="al" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="63.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Ask the</text>
<text x="63.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">model</text>
<line x1="122" y1="26.0" x2="146" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#al)"/>
<rect x="148" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="207.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Tool calls?</text>
<text x="207.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">no: done</text>
<line x1="266" y1="26.0" x2="290" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#al)"/>
<rect x="292" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="351.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Gate each</text>
<text x="351.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">call</text>
<line x1="410" y1="26.0" x2="434" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#al)"/>
<rect x="436" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="495.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Run and</text>
<text x="495.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">audit</text>
<line x1="554" y1="26.0" x2="578" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#al)"/>
<rect x="580" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="639.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Results back</text>
<text x="639.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">to model</text>
</svg>

The loop in `_work` runs `for step in range(1, max_steps + 1)`. The limit is the `max_steps` setting, 20 by default. Each pass does this:

1. Check the spend meter (`SpendMeter.check`). If the daily limit is reached, the task fails with the reason.
2. Redact the system prompt and build a `ModelRequest` from the conversation and the tool list.
3. Call `model.complete`. A `ModelError` ends the task as failed, with the error kind only.
4. Record a `model_call` event: model, tokens in and out, and how long it took.
5. If the reply was cut off at the token limit, stop. Its tool calls are dropped unread, because a half-written call must never run.
6. If the reply has no tool calls, return `Succeeded`. Otherwise run each call through `_call_tool` and append the results for the next pass.

If the loop ends without a final answer, the task fails with "step limit reached".

## How it ends

| Ending | When |
|---|---|
| `Succeeded` | The model answered with no tool call. |
| `Failed` | The model call failed, the reply was cut off, the step limit was reached, the spend limit was reached, the audit log was unavailable, or a client's task was not approved. |
| `Cancelled` | The user cancelled, or the server stopped. |

## Why it is written this way

- **An action must be recordable.** If the audit log cannot be written, `run` catches `AuditError` and fails the task. Nothing runs that cannot be recorded.
- **Tool output is data.** `untrusted()` wraps every result in tags and breaks any closing tag inside it, so a web page or file cannot end the wrapper and pose as an instruction. The system prompt tells the model to treat it that way and never as approval.
- **Secrets are removed on the way out.** The task text, history, system prompt, model reply and tool output all pass through the `Redactor` before they are sent or stored.
- **A bad tool call is not run.** If the arguments are not valid JSON, the gate is skipped and a `Reject` goes back to the model so it can send the call again.
- **Small and replaceable.** `with_model` and `with_system_prompt` build a copy with one part changed, so a chat can switch model without a new agent class.

## The pieces it is given

`ToolLoopAgent(model, tools, gate, max_steps, name, system_prompt, meter)`. The model is a `ModelProvider`, the tools are a `ToolRegistry`, and the gate is a `PermissionGate`. A second argument on each run, `AgentContext`, carries the approver, the audit log, the clock, the redactor and the reporter that feeds the screen.

## Next

Continue with [The permission gate](/architecture/permission-gate/).
