---
title: "Model adapters"
description: "How Sakha talks to model providers through a few thin HTTP adapters with your own keys."
---

Sakha does not ship a model. You bring your own key for a provider, and Sakha sends it text and reads text back. The adapters are thin HTTP clients with no vendor SDK, so adding or auditing a provider is small, and the only thing that ever leaves for a model is text.

## The pieces

<svg role="img" viewBox="0 0 702 52" width="100%" style="max-width:702px" xmlns="http://www.w3.org/2000/svg">
<title>Model adapter path</title>
<defs><marker id="ma" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="63.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Agent loop</text>
<text x="63.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">ModelRequest</text>
<line x1="122" y1="26.0" x2="146" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ma)"/>
<rect x="148" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="207.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Adapter</text>
<text x="207.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">builds JSON</text>
<line x1="266" y1="26.0" x2="290" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ma)"/>
<rect x="292" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="351.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">HttpTransport</text>
<text x="351.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">one POST</text>
<line x1="410" y1="26.0" x2="434" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ma)"/>
<rect x="436" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="495.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Provider</text>
<text x="495.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">reply</text>
<line x1="554" y1="26.0" x2="578" y2="26.0" stroke="currentColor" stroke-width="1.5" marker-end="url(#ma)"/>
<rect x="580" y="4" width="118" height="44" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="639.0" y="23.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">ModelResponse</text>
<text x="639.0" y="38.0" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">text, calls</text>
</svg>

Core defines what an adapter must do and nothing more: `ModelProvider` in `src/agentos/core/models.py` has a `spec` and one async method, `complete(request, on_text)`. It takes a `ModelRequest` (system prompt, messages, tool specs) and returns a `ModelResponse` (parts, token usage, and whether it was cut off). A failure raises `ModelError` with a kind, and the loop reports only the kind.

## The adapters

| Adapter | File | Providers |
|---|---|---|
| `AnthropicModel` | `src/agentos/models/anthropic.py` | Anthropic |
| `GeminiModel` | `src/agentos/models/gemini.py` | Google Gemini |
| `OpenAiCompatibleModel` | `src/agentos/models/openai_compatible.py` | OpenAI, Together, Groq, DeepSeek, Qwen, DeepInfra, Ollama |

The provider is chosen by the `model` setting as `provider:name`. The default is `openai:gpt-4.1-mini`. One adapter serves the seven OpenAI-style providers from a table of base URLs, which keeps the code small. Only Ollama runs without a key, on `http://localhost:11434`.

## Why they are built this way

- **Thin on purpose.** An SDK is a large outside dependency that sees your key. A small HTTP client can be read in an afternoon and replaced with a recorded fixture in tests.
- **One transport.** All adapters post through `HttpTransport` in `src/agentos/models/http.py`. Tests pass a fake transport with recorded replies, so no test touches the network. The real one never follows redirects, so a key is never re-sent to another host.
- **Fixed hosts.** Each provider's address is fixed in code (`models/hosts.py` reads it back). The hosts are the only place a key is sent.
- **Streaming is the same result.** With `on_text` set the reply arrives in pieces through server-sent events (`models/sse.py`). The response returned at the end is the same either way.
- **A cut-off reply is never acted on.** If the provider says the reply stopped at the token limit, the tool calls are dropped, and the task ends saying so.
- **No retries.** A failed call ends the task with its kind. Hiding retries would hide cost and hide failures.

## Where the key comes from

The key is looked up in this order by `LayeredSecretStore` in `src/agentos/cli/secrets.py`: a key typed for this run, the environment, a `.env` file (development mode only), the keychain, then a key file. It is wrapped in a `Secret` and added to the `Redactor`, so it is removed from anything written or sent afterwards (invariant 4). `agentos keys` adds one. See [Model key](/safety/model-key/).

## Cost control

`SpendMeter` in `src/agentos/core/pricing.py` counts tokens and, if prices are set, dollars per UTC day. The agent loop asks it before every model call. Settings: `server.daily_token_budget`, `server.daily_spend_limit_usd`, `orders.daily_token_budget`.

## Next

Continue with [Connectors and MCP](/architecture/connectors-and-mcp/).
