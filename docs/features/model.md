# Model
**What:** which AI model the agent uses.

**Use**
- Default: `openai:gpt-4.1-mini`.
- In the chat: `/model` opens a picker, or `/model provider:name`.
- A provider you have not used yet asks first, naming its host, then asks for its key if missing.
- Afterwards it asks whether to keep it as the default (written to `config.toml`).
- Providers: anthropic, gemini, openai, together, groq, deepseek, qwen, deepinfra, ollama.

**Consequences**
- Switching sends the conversation so far to the new provider.
- The switch and the default change are audited. Keys are never recorded.
