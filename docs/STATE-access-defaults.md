# State of the `access-defaults` step

PM-owned. Plan: `docs/PLAN.md` section 25 (ACD); items 192-198 in `docs/TODO.md`. Owner approved the plan 2026-12-26. PRs for items go into `access-defaults`; one PR (#188) into `main` at the end.

Order: 192, 193, then 194 and 196, then 195 and 198, then 197. One worker at a time (memory). Mutation: per item on security-critical code, per function, one run at a time under the local lock `/private/tmp/agentos-mutmut.lock` (the owner's batched-pass order of 2026-12-26 was superseded the same day).

| Item | Status |
|---|---|
| 192-198 | all merged into `access-defaults` (#197, #205, #207, #208, #209, #211, #212) plus follow-ups #213 (default-read tests), #217 (survivor tests), #220 (review fixes) |
| Whole suite | 6156 passed on the tip after #220; ruff, format, pyright clean |
| Review | independent review done 2026-12-31; fixes F1-F4, F6, F8 merged; F5 (mark defaults even when none exist) not done: it breaks 5 existing workspace tests, owner decision pending; F7 left as is |
| Mutation | 192 done; 193 done, survivors killed by #213; 194 and 196 partly done, survivors killed by #217; final run on the current tip queued behind the lock (`mut195.sh`) |
| Left | final mutation result, PR into `main` (not merged by the PM), live re-record of 14 stale eval recordings (owner yes needed) |
