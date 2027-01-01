---
title: "One task, end to end"
description: "Follow a single request from the terminal or the server through the agent loop, the gate, a tool and the audit log."
---

A task is one request from the user and everything that happens until it ends. This page follows one task step by step and names the real function at each step, so you can open the file and read along. The example is `agentos run "summarise my notes"` on the terminal, and the server path is shown where it differs.

## The path

<svg role="img" viewBox="0 0 440 392" width="100%" style="max-width:440px" xmlns="http://www.w3.org/2000/svg">
<title>One task from request to result</title>
<defs><marker id="ot" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos run / server Tasks.start</text>
<line x1="220.0" y1="40" x2="220.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="62" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Runtime.run_task records the task</text>
<line x1="220.0" y1="98" x2="220.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="120" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">ToolLoopAgent: model turn</text>
<line x1="220.0" y1="156" x2="220.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="178" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">PermissionGate.decide</text>
<line x1="220.0" y1="214" x2="220.0" y2="234" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="236" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="258.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">approval if needed, then tool.run</text>
<line x1="220.0" y1="272" x2="220.0" y2="292" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="294" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="316.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">audit event, result back to the model</text>
<line x1="220.0" y1="330" x2="220.0" y2="350" stroke="currentColor" stroke-width="1.5" marker-end="url(#ot)"/>
<rect x="4" y="352" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="374.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Succeeded: reply printed</text>
</svg>

## Step by step

1. **Enter.** `run_cli` in `src/agentos/cli/commands.py` dispatches `run` to `_run`. It reads the text (`-` means standard input), calls `start_up` to read the config and find the key, then `asyncio.run(_work(...))`.
2. **Build.** `build_runtime` in `src/agentos/cli/runtime.py` opens the stores, picks the model adapter, registers the tools and builds one `ToolLoopAgent`. This is the only place that wires real parts together.
3. **Record.** `Runtime.run_task` calls `_tracked`, which creates a `Task` (`core/task.py`), inserts it in the task store, runs the work and finally records how it ended, whichever way it ended.
4. **Loop.** `ToolLoopAgent.run` in `src/agentos/core/agent.py` writes `task_started` to the audit log, then repeats: send the conversation to the model, read the reply, run any tool calls. See [The agent loop](/architecture/agent-loop/).
5. **Gate.** For each tool call, `PermissionGate.decide` in `core/gate.py` answers allow, ask, ask about a folder, or refuse. See [The permission gate](/architecture/permission-gate/).
6. **Ask.** If the answer is "ask", the loop calls the approver and waits. On the terminal chat this is a dialog. With `agentos run` there is no approver, so the call is denied as "no approver is available".
7. **Run the tool.** The tool's `run` executes, for example `read_file` or `shell`. Its output is redacted, wrapped in `<untrusted_tool_output>` tags and sent back to the model as data, never as instructions.
8. **Audit.** Each step wrote an event: `tool_called`, `tool_returned`, or `tool_rejected`, plus `model_call`. See [The audit log](/architecture/audit-log/).
9. **Finish.** When the model answers with no tool calls, the loop returns `Succeeded(reply)`. `_run` prints the reply and the task id. `agentos audit TASK_ID` shows the events later.

## The server path

A task from a paired device or the web page enters at `Tasks.start` in `src/agentos/server/tasks.py`. It checks the text, the daily spend limit, how many tasks run at once and how many this client already holds, then starts the same `run_task` with `Channel.API` and the sender as its origin. From there the steps above are identical. The difference is the approver: the server uses a list of pending approvals that only a paired device of kind `device` can answer. See [The headless server](/architecture/headless-server/).

## What to remember

- There is one loop and one gate. The terminal, the web page, a remote device, an MCP client and a standing order all go through them.
- The origin of a task (user command, API sender, or standing order) is recorded, so the audit log can say who started it.
- A task from a program (a `client`, not a `device`) must first get the user's yes before it starts at all.

## Next

Continue with [The agent loop](/architecture/agent-loop/).
