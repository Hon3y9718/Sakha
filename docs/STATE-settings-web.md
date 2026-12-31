# State: settings-web

Items 177, 178, 179, 184 and 185 are merged into `settings-web` (PRs #226, #227, #230, #231). One pull request into `main` follows.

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
