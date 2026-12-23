"""Chat completions over HTTP for OpenAI and every provider that copies its protocol."""

from __future__ import annotations

import json
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Annotated, Literal, cast

from pydantic import BaseModel, Field, ValidationError

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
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
    TextSink,
    ToolCall,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.http import HttpTransport, send_json
from agentos.models.sse import stream_sse, tool_arguments

_CUT_OFF = "length"  # the finish reason of a reply that hit the limit
MAX_CALLS = 256  # the most tool calls one reply may hold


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
    finish_reason: str | None = None


class _UsageIn(BaseModel):
    prompt_tokens: int
    completion_tokens: int


class _Reply(BaseModel):
    choices: Annotated[list[_Choice], Field(min_length=1)]
    usage: _UsageIn


class OpenAiCompatibleModel(ModelProvider):
    """A `ModelProvider` for the OpenAI chat protocol. Only Ollama can do without a key."""

    def __init__(
        self,
        spec: ModelSpec,
        transport: HttpTransport,
        key: Secret | None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        endpoint = ENDPOINTS.get(spec.provider)
        if endpoint is None:
            raise ValueError(f"{spec.provider.value} does not use the OpenAI chat protocol")
        if key is None and spec.provider is not Provider.OLLAMA:
            raise ValueError(f"{spec.provider.value} needs an API key")
        self._spec = spec
        self._transport = transport
        self._key = key
        self._endpoint = endpoint
        self._limit = max_output_tokens

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        headers = {"Content-Type": "application/json"}
        if self._key is not None:
            headers["Authorization"] = f"Bearer {self._key.reveal()}"
        url = f"{self._endpoint.base_url}/chat/completions"
        body = self._body(request)
        if on_text is None:
            return _parse(await send_json(self._transport, url, headers, body), self._limit)
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
        return await _stream(self._transport, url, headers, body, on_text, self._limit)

    def _body(self, request: ModelRequest) -> JsonObject:
        messages: list[JsonObject] = [{"role": "system", "content": request.system}]
        for message in request.messages:
            messages.extend(_wire(message))
        body: JsonObject = {
            "model": self._spec.model,
            self._endpoint.token_field: self._limit,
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


def _parse(reply: str, limit: int) -> ModelResponse:
    """Turns the provider's reply text into a response; the message never repeats it."""
    try:
        parsed = _Reply.model_validate_json(reply)
        message = parsed.choices[0].message
        cut_off = parsed.choices[0].finish_reason == _CUT_OFF
        parts: list[Part] = [TextPart(message.content)] if message.content else []
        for call in [] if cut_off else message.tool_calls or []:
            arguments = json.loads(call.function.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("tool arguments are not a JSON object")
            parts.append(ToolCall(call.id, call.function.name, cast("JsonObject", arguments)))
    except ValidationError, ValueError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    usage = Usage(parsed.usage.prompt_tokens, parsed.usage.completion_tokens)
    return ModelResponse(tuple(parts), usage, limit if cut_off else None)


class _FunctionDelta(BaseModel):
    name: str | None = None
    arguments: str | None = None


class _ToolDelta(BaseModel):
    index: Annotated[int, Field(ge=0, le=MAX_CALLS)]
    id: str | None = None
    function: _FunctionDelta | None = None


class _Delta(BaseModel):
    content: str | None = None
    tool_calls: list[_ToolDelta] | None = None


class _StreamChoice(BaseModel):
    delta: _Delta = _Delta()
    finish_reason: str | None = None


class _StreamChunk(BaseModel):
    choices: list[_StreamChoice] | None = None
    usage: _UsageIn | None = None
    error: JsonValue | None = None


@dataclass(slots=True)
class _Call:
    id: str | None = None
    name: str | None = None
    arguments: list[str] = field(default_factory=list[str])


async def _stream(
    transport: HttpTransport,
    url: str,
    headers: dict[str, str],
    body: JsonObject,
    on_text: TextSink,
    limit: int,
) -> ModelResponse:
    """Reads a streamed reply, handing over text as it comes; same response as `_parse`."""
    text: list[str] = []
    calls: dict[int, _Call] = {}
    usage = Usage(0, 0)
    finished = cut_off = False
    async with aclosing(stream_sse(transport, url, headers, body)) as events:
        async for payload in events:
            if payload == "[DONE]":
                finished = True
                break
            if not payload:
                continue
            try:
                chunk = _StreamChunk.model_validate_json(payload)
            except ValidationError:
                raise ModelError(
                    "malformed", "the provider's reply could not be understood"
                ) from None
            if chunk.error is not None:
                raise ModelError("http", "the provider reported an error while replying")
            if chunk.choices is None and chunk.usage is None:
                raise ModelError("malformed", "the provider's reply could not be understood")
            if chunk.usage is not None:
                usage = Usage(chunk.usage.prompt_tokens, chunk.usage.completion_tokens)
            for choice in chunk.choices or []:
                if choice.delta.content:
                    text.append(choice.delta.content)
                    on_text(choice.delta.content)
                for delta in choice.delta.tool_calls or []:
                    call = calls.setdefault(delta.index, _Call())
                    call.id = delta.id or call.id
                    if delta.function is not None:
                        call.name = delta.function.name or call.name
                        call.arguments.append(delta.function.arguments or "")
                finished = finished or choice.finish_reason is not None
                cut_off = cut_off or choice.finish_reason == _CUT_OFF
    if not finished:
        raise ModelError("malformed", "the provider's reply ended early")
    parts: list[Part] = [TextPart("".join(text))] if text else []
    for _index, call in sorted({} if cut_off else calls.items()):
        if call.id is None or call.name is None:
            raise ModelError("malformed", "a tool call in the reply was incomplete")
        parts.append(ToolCall(call.id, call.name, tool_arguments("".join(call.arguments))))
    return ModelResponse(tuple(parts), usage, limit if cut_off else None)
