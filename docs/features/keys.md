# API keys
**What:** bring-your-own keys for model providers.

**Use**
- `agentos keys`, or `/keys` in the chat: pick a provider, type the key (hidden).
- Looked up in order: environment variable, `.env` (development mode only), system keychain.
- Saved to the keychain. With no keychain (a server) it is used for that run only.

**Consequences**
- A key is never printed, logged, put in config or sent in a prompt.
- A key added mid-session is hidden everywhere from then on.
- `config.toml` rejects anything that looks like a key.
