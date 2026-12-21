"""Anthropic's Messages API over HTTP."""

from __future__ import annotations

from pydantic import BaseModel, ValidationError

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
from agentos.models.http import HttpTransport, send_json

MAX_TOKENS = 4096  # the most reply one call may ask for: a cap on what a call can cost
URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"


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


class AnthropicModel(ModelProvider):
    """A `ModelProvider` for Claude models."""

    def __init__(self, spec: ModelSpec, transport: HttpTransport, key: Secret) -> None:
        if spec.provider is not Provider.ANTHROPIC:
            raise ValueError(f"{spec.provider.value} does not use the Anthropic protocol")
        self._spec = spec
        self._transport = transport
        self._key = key

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(self, request: ModelRequest) -> ModelResponse:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self._key.reveal(),
            "anthropic-version": VERSION,
        }
        return _parse(await send_json(self._transport, URL, headers, self._body(request)))

    def _body(self, request: ModelRequest) -> JsonObject:
        body: JsonObject = {
            "model": self._spec.model,
            "max_tokens": MAX_TOKENS,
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


def _parse(reply: str) -> ModelResponse:
    """Turns the reply text into a response; the message never repeats it."""
    try:
        parsed = _Reply.model_validate_json(reply)
    except ValidationError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    parts: list[Part] = []
    for block in parsed.content:
        if block.type == "text" and block.text:
            parts.append(TextPart(block.text))
        elif block.type == "tool_use":
            if block.id is None or block.name is None or block.input is None:
                raise ModelError("malformed", "a tool call in the reply was incomplete")
            parts.append(ToolCall(block.id, block.name, block.input))
    return ModelResponse(tuple(parts), Usage(parsed.usage.input_tokens, parsed.usage.output_tokens))
