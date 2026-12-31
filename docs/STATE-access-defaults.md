# State of the `access-defaults` step

PM-owned. Plan: `docs/PLAN.md` section 25 (ACD); items 192-198 in `docs/TODO.md`. Owner approved the plan 2026-12-26. PRs for items go into `access-defaults`; one PR (#188) into `main` at the end.

Order: 192, 193, then 194 and 196, then 195 and 198, then 197. One worker at a time (memory). Mutation: per item on security-critical code, per function, one run at a time under the local lock `/private/tmp/agentos-mutmut.lock` (the owner's batched-pass order of 2026-12-26 was superseded the same day).

| Item | Status |
|---|---|
| 192 workspace | merged (#197); mutation done: 5 survivors, all equivalent or message wording |
| 193 default reads | merged (#205); mutation queued |
| 194 dialog | worker running in AgentOS-wt/ad-194 |
| 196 server scope | worker running in AgentOS-wt/ad-196 |
| 195 folders reset | waiting |
| 198 remove start question | waiting |
| 197 evals | waiting |
