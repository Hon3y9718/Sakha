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

## Mutation targets still wanted (changed functions only; for the GitHub mutation workflow, one runner per line)
Done locally and clean enough: `agentos.cli.workspace.*` (192, survivors equivalent or wording), `agentos.cli.defaultreads.*` (193, survivors killed by #213).
Not finished locally (run these on GitHub; survivors from the partial local run were fixed by #217 and #220, so expect fewer):
- `agentos.tools.folders.xǁAllowedFoldersǁ*` and `agentos.tools.folders.x_*` (resolve, `__init__`, `_open_root`, `_protected`, `_home_refused`, `requested`, `allows`, `outside`, `_locate`, `_absolute`)
- `agentos.tools.folderaccess.*`
- `agentos.core.agent.xǁToolLoopAgentǁ_call_tool*`, `xǁToolLoopAgentǁ_grant*`, `xǁToolLoopAgentǁ_record_repeats*`, `agentos.core.agent.x__needs_grant_text*`
- `agentos.tools.shell.x_sandbox_config*`, `agentos.tools.shell.x__readable_around*`
- `agentos.cli.runtime.x__allowed_folders*`
- `agentos.cli.foldergrants.*` (`reset`, `_source`, `lines`, `FolderAccess.grant`/`deny`, `TerminalGrantAsker.ask`)
- `agentos.cli.home.x__set_value*`, `agentos.cli.home.x_mark_*`
- `agentos.evals.run.xǁ_ScriptedFoldersǁ*`, `agentos.evals.grade.x_grade*`, `agentos.evals.replay.x__masked*`, `agentos.evals.replay.x__in_case*`
Decided by the owner 2026-12-31: `[access] defaults_applied` is written only when at least one default folder was granted (see DECISIONS and design/shell.md).

### GitHub mutation targets (JSON, one runner per entry)
```json
[
  "agentos.tools.folders.xǁAllowedFoldersǁ*",
  "agentos.tools.folders.x_*",
  "agentos.tools.folderaccess.*",
  "agentos.core.agent.xǁToolLoopAgentǁ_call_tool*",
  "agentos.core.agent.xǁToolLoopAgentǁ_grant*",
  "agentos.core.agent.xǁToolLoopAgentǁ_record_repeats*",
  "agentos.core.agent.x__needs_grant_text*",
  "agentos.tools.shell.x_sandbox_config*",
  "agentos.tools.shell.x__readable_around*",
  "agentos.cli.runtime.x__allowed_folders*",
  "agentos.cli.foldergrants.*",
  "agentos.cli.home.x__set_value*",
  "agentos.cli.home.x_mark_*",
  "agentos.evals.run.xǁ_ScriptedFoldersǁ*",
  "agentos.evals.grade.x_grade*",
  "agentos.evals.replay.x__masked*",
  "agentos.evals.replay.x__in_case*"
]
```
