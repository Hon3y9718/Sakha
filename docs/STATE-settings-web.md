# State: settings-web

Items 177, 178, 179, 184 and 185 are merged into `settings-web` (PRs #226, #227, #230, #231), with review fixes #235, #246 (mutation tests) and #250 (no self-approval of a settings request, `mcp.server` console-only, request audited when raised, Ollama first run). The pull request into `main` is #241.

## Mutation targets for GitHub (not run locally)

The coordinator dispatches these through `mutation.yml`:

```json
["agentos.server.config.xǁConfigApiǁ*", "agentos.web.configpages.*", "agentos.web.session.xǁSessionsǁentered*", "agentos.cli.serve.x_apply_config*", "agentos.cli.settingsvc.xǁSettingsServiceǁensure_first_config*", "agentos.cli.settingsvc.xǁSettingsServiceǁrefuse_widening*", "agentos.cli.settingsvc.xǁSettingsServiceǁapply_widening*", "agentos.cli.remote.x_remote_config*", "agentos.cli.remote.x__key*", "agentos.cli.remote.x__set*", "agentos.cli.remote.x__settings*", "agentos.cli.remote.x__show_settings*", "agentos.cli.remote.x__refusal*", "agentos.tools.agentos.xǁAgentosPairToolǁ*", "agentos.cli.owntools.x__pair*", "agentos.cli.devices.x_make_pairing_code*", "agentos.cli.settingsvc.xǁSettingsServiceǁrecord_request*", "agentos.server.approvals.*"]
```

## Gaps and follow-ups

- Pairing from chat works only in the terminal chat. Web and phone chat pass no private display, so the tool refuses and points to `agentos devices add` (SELF-3 asks for the task's own channel).
- Reload after an applies-now change swaps the model and key on the live runtime; the redactor and spend and token limits stay as at start.
- `server/config.py` imports the settings service from the cli package (it lives there); moving it to `store` is a later cleanup.
- A paired device may approve a widening request another device sent (devices only, clients never).
- Web: no success notice after saving a plain setting; no Settings link in the shell menu (Account page only).
- `docs/design/cli.md` does not yet mention `remote config`; SET-17 (phone contract in `docs/design/mobile.md`) is not written.

## Mutation result (GitHub runs 52975318709, 52979809897, 52982362035)

- Survivors left after the tests of #246 and #250 were read by hand: the ones seen are wording, log event names, the `reason` text, `task=None` and `_waiting.add(None)` bookkeeping, and the actor name given to a read (`needs_key`, `record_request`, `_decide`, `submit`): cosmetic or equivalent.
- Not read one by one: `server.approvals` (`_forbidden`, `_answer_fields`, `Approvals.answer` mutants 42, 46-49, `routes`) and the page glue in `web.configpages`. The approvals module is older code; the new self-answer check is lines 133-138 of `src/agentos/server/approvals.py` and has tests for own approve (403), own deny (allowed) and another device (allowed). A follow-up could add a test that a different tool's request raised by the same device is still answerable.
- Target `agentos.cli.remote.x__settings*` failed once in the clean-suite check on a timing test (`test_eli_6`); its survivors in the later run are all wording.
