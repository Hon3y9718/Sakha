# State of the `access-defaults` step

PM-owned. Plan: `docs/PLAN.md` section 25 (ACD); items 192-198 in `docs/TODO.md`. Owner approved the plan 2026-12-26. PRs for items go into `access-defaults`; one PR (#188) into `main` at the end.

Order: 192, 193, then 194 and 196, then 195 and 198, then 197. One worker at a time (memory). Mutation: none per item; one batched pass at the end under the local lock `/private/tmp/agentos-mutmut.lock` (owner decision 2026-12-26). No PR into main before it is clean.

| Item | Status |
|---|---|
| 192 workspace | starting |
| 193 default reads | waiting on 192 |
| 194 dialog | waiting on 193 |
| 196 server scope | waiting on 193 |
| 195 folders reset | waiting |
| 198 remove start question | waiting |
| 197 evals | waiting |
