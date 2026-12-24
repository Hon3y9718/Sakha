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
- One adapter, `OpenAiCompatibleModel`, serves OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra and Ollama from a table of base URLs. Only Ollama needs no key; OpenAI names its reply cap `max_completion_tokens`, the others `max_tokens`. Reply cap per call: `max_output_tokens` in the config (default 4096, at most 32768).
- Only Together, OpenAI and Gemini can be checked live (the Anthropic and Groq accounts have no credit); the Groq, DeepSeek, Qwen and DeepInfra base URLs are from their documentation and unverified.
- Whole replies and streamed replies (server-sent events), no retries in step 1. Recorded real replies from Gemini, OpenAI and Together are the fixtures (`recorded_*`).
- A reply cut off at the token limit drops its tool calls unread, and the task ends saying so. A tool call whose arguments are not valid JSON is answered to the model as an error it can fix, and never run.
- The default model is `openai:gpt-4.1-mini`; `/model` switches provider and model in the chat.
- Gemini tool calls without ids get stable generated ids (`gemini-call-<turn>-<index>`); the turn is the number of model replies already in the conversation, an id Gemini supplies is kept, and a result is sent back with the name of the call it answers. Thinking tokens count as output tokens. A 400 containing `API_KEY_INVALID` is an `auth` error. Checked live 2026-12-22 with the cheap models of Gemini, OpenAI and Together, whole and streamed, with tool calls. Gemini 2.5 puts an opaque `thoughtSignature` on a function-call part and refuses the next turn unless it is sent back on that part; `ToolCall.signature` carries it (never shown or logged). Found live 2026-12-23, fixed in item 23b.
- Keys come from the environment or `.env` (never read by the coding session); `scripts/check_keys.py`
  confirms they are accepted by calling each provider's list-models endpoint.
- HTTP: `httpx` (async). TLS uses the system's `ssl` module with the `certifi` CA bundle
  (MPL-2.0, used unmodified).
- `AnthropicModel` posts to `/v1/messages` with `x-api-key` and `anthropic-version`. Anthropic supplies the tool-call ids; empty text blocks are left out of requests (Anthropic rejects them) and unknown reply blocks such as thinking are ignored. Its 529 "overloaded" is an `http` error. Checked against recorded fixtures only: the account has no credit.
