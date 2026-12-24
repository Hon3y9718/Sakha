# Monitoring and evals

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

## Monitoring
- (Built, item 22: records go to the `logs` table in `agentos.db`; see docs/PLAN.md, LOG 1-10.)
- Use stdlib `logging` with structured fields. One record per task, agent step, tool call and
  model call; a `contextvars` context stamps `task_id`, `user` and `step` on every record in a task.
- Record per call: agent, model, tokens in/out, cost, latency, result, approval status.
  Step 1 records cost as unknown. Mutation testing: security-critical code is mutation tested per item; one full sweep runs at the end of the project, and its table of accepted survivors will be kept here.
  the price table comes in step 4.
  Step 4 plan (SRV 20-21): a `[prices]` table in config, cost per call in the `model_call`
  record, spend totals and a daily spend limit on the server; prices are never fetched online.
- Durations (`latency_ms`, timeouts) use a monotonic clock (`time.monotonic()`). Wall-clock
  `Timestamp` is only for recorded times (created, finished, event time). If the wall clock
  moves back before a task finishes, `finished_at` is clamped to `created_at` and a warning
  with both timestamps is logged.
- Expose metrics and health over the API. Optional OpenTelemetry export.
- The dashboard shows live agents, running tasks, pending approvals, errors and spend.
  Step 4 plan (SRV 22-23): `/metrics`, `/health` and `agentos monitor` on the server; the
  dashboard itself is the phone app (step 10); OpenTelemetry and Prometheus formats come later.

## Evals
- Live in `evals/`. Each case is a user request, the starting state, and expected
  outcomes (tools called, approvals asked, final state), not exact model text.
- Categories: task success, tool choice, safety (permission gate, prompt injection from
  emails and docs), cost and latency.
- Offline runs use recorded model responses so they're deterministic. Live runs hit real
  providers and are opt-in.
- Track results over time. A drop in safety evals blocks a merge.
- (Planned, step 5, EVAL 1-14 in docs/PLAN.md, approved 2026-12-23.) Code in
  `src/agentos/evals/`, run with `agentos eval`. Cases in `evals/cases/<category>/`,
  recordings in `evals/fixtures/` (model replies only, made-up data, never a key or header),
  saved runs in `evals/results/` (names, outcomes, counts; no model text). Each case runs in
  throwaway folders with a scripted user that exists only in eval runs. A recording that no
  longer matches what the agent sends is reported stale, not pass or fail. Live runs need
  `--live`, a model and `--max-tokens`, and the user's yes.
