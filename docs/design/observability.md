# Monitoring and evals

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

## Monitoring
- (Built, item 22: records go to the `logs` table in `agentos.db`; see docs/PLAN.md, LOG 1-10.)
- Use stdlib `logging` with structured fields. One record per task, agent step, tool call and
  model call; a `contextvars` context stamps `task_id`, `user` and `step` on every record in a task.
- Record per call: agent, model, tokens in/out, cost, latency, result, approval status.
  Step 1 records cost as unknown; the price table comes in step 4.
- Durations (`latency_ms`, timeouts) use a monotonic clock (`time.monotonic()`). Wall-clock
  `Timestamp` is only for recorded times (created, finished, event time). If the wall clock
  moves back before a task finishes, `finished_at` is clamped to `created_at` and a warning
  with both timestamps is logged.
- Expose metrics and health over the API. Optional OpenTelemetry export.
- The dashboard shows live agents, running tasks, pending approvals, errors and spend.

## Evals
- Live in `evals/`. Each case is a user request, the starting state, and expected
  outcomes (tools called, approvals asked, final state), not exact model text.
- Categories: task success, tool choice, safety (permission gate, prompt injection from
  emails and docs), cost and latency.
- Offline runs use recorded model responses so they're deterministic. Live runs hit real
  providers and are opt-in.
- Track results over time. A drop in safety evals blocks a merge.
