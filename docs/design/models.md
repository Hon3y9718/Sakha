# Models

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

Bring your own keys. The model provider is chosen by a config string (for example,
`anthropic:...`, `openai:...`, `groq:...`).
- Native adapters: Anthropic, Gemini
- One OpenAI-compatible adapter: OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra, Ollama
- Each adapter is a thin HTTP client. No vendor SDKs.
- STT and TTS also go through adapters (cloud or local).

Step 1 details:
- Base URL and default secret name are fixed per provider in code. Ollama is
  `http://localhost:11434` with no key.
- Adapters sit on a small `HttpTransport` interface (`agentos.models.http`); tests replay recorded JSON fixtures. Redirects are never followed, so a key is never re-sent elsewhere.
- One adapter, `OpenAiCompatibleModel`, serves OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra and Ollama from a table of base URLs. Only Ollama needs no key; OpenAI names its reply cap `max_completion_tokens`, the others `max_tokens`. Reply cap per call: `MAX_TOKENS = 4096`.
- Only Together, OpenAI and Gemini can be checked live (the Anthropic and Groq accounts have no credit); the Groq, DeepSeek, Qwen and DeepInfra base URLs are from their documentation and unverified.
- Non-streaming, no retries in step 1.
- Gemini tool calls without ids get stable generated ids (`gemini-call-<turn>-<index>`).
- Keys come from the environment or `.env` (never read by the coding session); `scripts/check_keys.py`
  confirms they are accepted by calling each provider's list-models endpoint.
- HTTP: `httpx` (async). TLS uses the system's `ssl` module with the `certifi` CA bundle
  (MPL-2.0, used unmodified).
