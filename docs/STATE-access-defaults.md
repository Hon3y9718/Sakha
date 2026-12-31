# State of the `access-defaults` step

PM-owned. Plan: `docs/PLAN.md` section 25 (ACD); items 192-198 in `docs/TODO.md`. Owner approved the plan 2026-12-26. PRs for items go into `access-defaults`; one PR (#188) into `main` at the end.

Order: 192, 193, then 194 and 196, then 195 and 198, then 197. One worker at a time (memory). Mutation: per item on security-critical code, per function, one run at a time under the local lock `/private/tmp/agentos-mutmut.lock` (the owner's batched-pass order of 2026-12-26 was superseded the same day).

| Item | Status |
|---|---|
| 192 workspace | merged (#197); mutation done: 5 survivors, all equivalent or message wording |
| 193 default reads | merged (#205); mutation queued |
| 194 dialog | merged (#208); mutation queued |
| 196 server scope | merged (#207); mutation queued |
| 195 list source | merged (#209) |
| 198 remove start question | chat part: worker running (AgentOS-wt/ad-198); wizard part waits for the setup step in main |
| 197 evals | worker running (AgentOS-wt/ad-197) |
