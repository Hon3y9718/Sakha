"""Chat completions over HTTP for OpenAI and every provider that copies its protocol."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Annotated, Literal, cast

from pydantic import BaseModel, Field, ValidationError

from agentos.core.jsonvalue import JsonObject
from agentos.core.models import (
    AssistantMessage,
    Message,
    ModelError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Part,
    Provider,
    TextPart,
    ToolCall,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.http import HttpResponse, HttpTransport, TransportError

MAX_TOKENS = 4096  # the most reply one call may ask for: a cap on what a call can cost


@dataclass(frozen=True, slots=True)
class Endpoint:
    """Where a provider listens and what it calls the reply-length setting."""

    base_url: str
    token_field: Literal["max_tokens", "max_completion_tokens"]


ENDPOINTS: dict[Provider, Endpoint] = {
    Provider.OPENAI: Endpoint("https://api.openai.com/v1", "max_completion_tokens"),
    Provider.TOGETHER: Endpoint("https://api.together.xyz/v1", "max_tokens"),
    Provider.GROQ: Endpoint("https://api.groq.com/openai/v1", "max_tokens"),
    Provider.DEEPSEEK: Endpoint("https://api.deepseek.com", "max_tokens"),
    Provider.QWEN: Endpoint("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "max_tokens"),
    Provider.DEEPINFRA: Endpoint("https://api.deepinfra.com/v1/openai", "max_tokens"),
    Provider.OLLAMA: Endpoint("http://localhost:11434/v1", "max_tokens"),
}


class _Function(BaseModel):
    name: str
    arguments: str


class _ToolCallIn(BaseModel):
    id: str
    function: _Function


class _MessageIn(BaseModel):
    content: str | None = None
    tool_calls: list[_ToolCallIn] | None = None


class _Choice(BaseModel):
    message: _MessageIn


class _UsageIn(BaseModel):
    prompt_tokens: int
    completion_tokens: int


class _Reply(BaseModel):
    choices: Annotated[list[_Choice], Field(min_length=1)]
    usage: _UsageIn


class OpenAiCompatibleModel(ModelProvider):
    """A `ModelProvider` for the OpenAI chat protocol. Only Ollama can do without a key."""

    def __init__(self, spec: ModelSpec, transport: HttpTransport, key: Secret | None) -> None:
        endpoint = ENDPOINTS.get(spec.provider)
        if endpoint is None:
            raise ValueError(f"{spec.provider.value} does not use the OpenAI chat protocol")
        if key is None and spec.provider is not Provider.OLLAMA:
            raise ValueError(f"{spec.provider.value} needs an API key")
        self._spec = spec
        self._transport = transport
        self._key = key
        self._endpoint = endpoint

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(self, request: ModelRequest) -> ModelResponse:
        headers = {"Content-Type": "application/json"}
        if self._key is not None:
            headers["Authorization"] = f"Bearer {self._key.reveal()}"
        url = f"{self._endpoint.base_url}/chat/completions"
        try:
            reply = await self._transport.post_json(url, headers, self._body(request))
        except TransportError as error:
            raise ModelError("transport", str(error)) from None
        return _parse(reply)

    def _body(self, request: ModelRequest) -> JsonObject:
        messages: list[JsonObject] = [{"role": "system", "content": request.system}]
        for message in request.messages:
            messages.extend(_wire(message))
        body: JsonObject = {
            "model": self._spec.model,
            self._endpoint.token_field: MAX_TOKENS,
            "messages": list(messages),
        }
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in request.tools
            ]
        return body


def _wire(message: Message) -> list[JsonObject]:
    match message:
        case UserMessage(text):
            return [{"role": "user", "content": text}]
        case AssistantMessage(parts):
            text = "".join(part.text for part in parts if isinstance(part, TextPart))
            wire: JsonObject = {"role": "assistant", "content": text or None}
            calls = [part for part in parts if isinstance(part, ToolCall)]
            if calls:
                wire["tool_calls"] = [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {"name": call.name, "arguments": json.dumps(call.args)},
                    }
                    for call in calls
                ]
            return [wire]
        case ToolResultsMessage(results):
            return [
                {"role": "tool", "tool_call_id": r.call_id, "content": r.content} for r in results
            ]


def _parse(reply: HttpResponse) -> ModelResponse:
    """Turns the provider's reply into a response; the message never repeats the reply."""
    if reply.status in (401, 403):
        raise ModelError("auth", "the provider rejected the key")
    if reply.status == 429:
        raise ModelError("rate_limited", "the provider is limiting requests")
    if not 200 <= reply.status < 300:
        raise ModelError("http", f"the provider answered with status {reply.status}")
    try:
        parsed = _Reply.model_validate_json(reply.body)
        message = parsed.choices[0].message
        parts: list[Part] = [TextPart(message.content)] if message.content else []
        for call in message.tool_calls or []:
            arguments = json.loads(call.function.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("tool arguments are not a JSON object")
            parts.append(ToolCall(call.id, call.function.name, cast("JsonObject", arguments)))
    except ValidationError, ValueError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    usage = Usage(parsed.usage.prompt_tokens, parsed.usage.completion_tokens)
    return ModelResponse(tuple(parts), usage)
