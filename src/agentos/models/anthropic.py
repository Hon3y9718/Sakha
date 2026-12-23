"""Anthropic's Messages API over HTTP."""

from __future__ import annotations

from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import BaseModel, Field, ValidationError

from agentos.core.jsonvalue import JsonObject
from agentos.core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    AssistantMessage,
    Message,
    ModelError,
    ModelErrorKind,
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

MAX_BLOCKS = 256  # the most content blocks one reply may hold
URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
_CUT_OFF = "max_tokens"  # the stop reason of a reply that hit the limit


class _Block(BaseModel):
    type: str
    text: str | None = None
    id: str | None = None
    name: str | None = None
    input: JsonObject | None = None


class _UsageIn(BaseModel):
    input_tokens: int
    output_tokens: int


class _Reply(BaseModel):
    content: list[_Block]
    usage: _UsageIn
    stop_reason: str | None = None


class AnthropicModel(ModelProvider):
    """A `ModelProvider` for Claude models."""

    def __init__(
        self,
        spec: ModelSpec,
        transport: HttpTransport,
        key: Secret,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        if spec.provider is not Provider.ANTHROPIC:
            raise ValueError(f"{spec.provider.value} does not use the Anthropic protocol")
        self._spec = spec
        self._transport = transport
        self._key = key
        self._limit = max_output_tokens

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self._key.reveal(),
            "anthropic-version": VERSION,
        }
        body = self._body(request)
        if on_text is None:
            return _parse(await send_json(self._transport, URL, headers, body), self._limit)
        body["stream"] = True
        return await _stream(self._transport, URL, headers, body, on_text, self._limit)

    def _body(self, request: ModelRequest) -> JsonObject:
        body: JsonObject = {
            "model": self._spec.model,
            "max_tokens": self._limit,
            "system": request.system,
            "messages": [_wire(message) for message in request.messages],
        }
        if request.tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in request.tools
            ]
        return body


def _wire(message: Message) -> JsonObject:
    match message:
        case UserMessage(text):
            return {"role": "user", "content": text}
        case AssistantMessage(parts):
            blocks: list[JsonObject] = []
            for part in parts:
                if isinstance(part, ToolCall):
                    blocks.append(
                        {"type": "tool_use", "id": part.id, "name": part.name, "input": part.args}
                    )
                elif part.text:  # Anthropic rejects empty text blocks
                    blocks.append({"type": "text", "text": part.text})
            return {"role": "assistant", "content": list(blocks)}
        case ToolResultsMessage(results):
            answers: list[JsonObject] = []
            for r in results:
                answer: JsonObject = {
                    "type": "tool_result",
                    "tool_use_id": r.call_id,
                    "content": r.content,
                }
                if r.is_error:
                    answer["is_error"] = True
                answers.append(answer)
            return {"role": "user", "content": list(answers)}


def _parse(reply: str, limit: int) -> ModelResponse:
    """Turns the reply text into a response; the message never repeats it."""
    try:
        parsed = _Reply.model_validate_json(reply)
    except ValidationError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    cut_off = parsed.stop_reason == _CUT_OFF
    parts: list[Part] = []
    for block in parsed.content:
        if block.type == "text" and block.text:
            parts.append(TextPart(block.text))
        elif block.type == "tool_use" and not cut_off:
            if block.id is None or block.name is None or block.input is None:
                raise ModelError("malformed", "a tool call in the reply was incomplete")
            parts.append(ToolCall(block.id, block.name, block.input))
    usage = Usage(parsed.usage.input_tokens, parsed.usage.output_tokens)
    return ModelResponse(tuple(parts), usage, limit if cut_off else None)


class _StreamUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class _Start(BaseModel):
    usage: _StreamUsage = _StreamUsage()


class _Piece(BaseModel):
    type: str | None = None
    text: str | None = None
    partial_json: str | None = None
    stop_reason: str | None = None


class _ErrorIn(BaseModel):
    type: str = ""


class _Event(BaseModel):
    type: str
    index: Annotated[int, Field(ge=0, le=MAX_BLOCKS)] | None = None
    message: _Start | None = None
    content_block: _Block | None = None
    delta: _Piece | None = None
    usage: _StreamUsage | None = None
    error: _ErrorIn | None = None


@dataclass(slots=True)
class _Open:
    kind: str
    id: str | None = None
    name: str | None = None
    pieces: list[str] = field(default_factory=list[str])


_ERROR_KINDS: dict[str, ModelErrorKind] = {
    "authentication_error": "auth",
    "rate_limit_error": "rate_limited",
}


async def _stream(
    transport: HttpTransport,
    url: str,
    headers: dict[str, str],
    body: JsonObject,
    on_text: TextSink,
    limit: int,
) -> ModelResponse:
    """Reads a streamed reply, handing over text as it comes; same response as `_parse`."""
    blocks: dict[int, _Open] = {}
    tokens_in = tokens_out = 0
    finished = cut_off = False
    async with aclosing(stream_sse(transport, url, headers, body)) as events:
        async for payload in events:
            if not payload:
                continue
            try:
                event = _Event.model_validate_json(payload)
            except ValidationError:
                raise ModelError(
                    "malformed", "the provider's reply could not be understood"
                ) from None
            match event.type:
                case "message_start" if event.message is not None:
                    tokens_in = event.message.usage.input_tokens
                    tokens_out = event.message.usage.output_tokens
                case "content_block_start" if event.index is not None and event.content_block:
                    block = event.content_block
                    opened = _Open(block.type, block.id, block.name)
                    if block.type == "text" and block.text:
                        opened.pieces.append(block.text)
                        on_text(block.text)
                    blocks[event.index] = opened
                case "content_block_delta" if event.index in blocks and event.delta is not None:
                    opened = blocks[event.index]
                    if event.delta.type == "text_delta" and event.delta.text:
                        opened.pieces.append(event.delta.text)
                        on_text(event.delta.text)
                    elif event.delta.type == "input_json_delta":
                        opened.pieces.append(event.delta.partial_json or "")
                case "message_delta" if event.usage is not None:
                    tokens_out = event.usage.output_tokens
                    cut_off = event.delta is not None and event.delta.stop_reason == _CUT_OFF
                case "message_stop":
                    finished = True
                    break
                case "error":
                    kind = _ERROR_KINDS.get(event.error.type if event.error else "", "http")
                    raise ModelError(kind, "the provider reported an error while replying")
                case (
                    "content_block_start"
                    | "content_block_delta"
                    | "message_start"
                    | "message_delta"
                ):
                    raise ModelError("malformed", "the provider's reply could not be understood")
                case _:
                    pass  # pings, block ends and kinds of event this adapter does not use
    if not finished:
        raise ModelError("malformed", "the provider's reply ended early")
    parts: list[Part] = []
    for _index, opened in sorted(blocks.items()):
        if opened.kind == "text" and opened.pieces:
            parts.append(TextPart("".join(opened.pieces)))
        elif opened.kind == "tool_use" and not cut_off:
            if opened.id is None or opened.name is None:
                raise ModelError("malformed", "a tool call in the reply was incomplete")
            parts.append(ToolCall(opened.id, opened.name, tool_arguments("".join(opened.pieces))))
    return ModelResponse(tuple(parts), Usage(tokens_in, tokens_out), limit if cut_off else None)
