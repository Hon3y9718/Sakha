# State: settings-web

Items 177, 178, 179, 184 and 185 are merged into `settings-web` (PRs #226, #227, #230, #231). One pull request into `main` follows.

## Mutation targets for GitHub (not run locally)

The coordinator dispatches these through `mutation.yml`:

```json
["agentos.server.config.ConfigApi", "agentos.server.config._Config", "agentos.cli.serve.apply_config", "agentos.web.configpages", "agentos.web.session.Sessions.entered", "agentos.web.session.Sessions.needs_key", "agentos.cli.settingsvc.SettingsService.ensure_first_config", "agentos.cli.remote.remote_config", "agentos.tools.agentos.AgentosPairTool", "agentos.cli.owntools._pair", "agentos.cli.devices.make_pairing_code", "agentos.core.tools.user_display"]
```

## Gaps and follow-ups

- Pairing from chat works only in the terminal chat. Web and phone chat pass no private display, so the tool refuses and points to `agentos devices add` (SELF-3 asks for the task's own channel).
- Reload after an applies-now change swaps the model and key on the live runtime; the redactor and spend and token limits stay as at start.
- `server/config.py` imports the settings service from the cli package (it lives there); moving it to `store` is a later cleanup.
- A paired device may approve a widening request another device sent (devices only, clients never).
- Web: no success notice after saving a plain setting; no Settings link in the shell menu (Account page only).
- `docs/design/cli.md` does not yet mention `remote config`; SET-17 (phone contract in `docs/design/mobile.md`) is not written.
