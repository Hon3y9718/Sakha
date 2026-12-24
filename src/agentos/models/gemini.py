"""Google Gemini over HTTP (the generateContent API)."""

from __future__ import annotations

from contextlib import aclosing
from typing import Annotated
from urllib.parse import quote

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
from agentos.models.sse import stream_sse

_CUT_OFF = "MAX_TOKENS"  # the finish reason of a reply that hit the limit
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class _FunctionCall(BaseModel):
    id: str | None = None
    name: str
    args: JsonObject = {}


class _PartIn(BaseModel):
    text: str | None = None
    functionCall: _FunctionCall | None = None
    thoughtSignature: str | None = None


class _Content(BaseModel):
    parts: list[_PartIn] = []


class _Candidate(BaseModel):
    content: _Content
    finishReason: str | None = None


class _UsageIn(BaseModel):
    promptTokenCount: int
    candidatesTokenCount: int = 0
    thoughtsTokenCount: int = 0


class _Reply(BaseModel):
    candidates: Annotated[list[_Candidate], Field(min_length=1)]
    usageMetadata: _UsageIn


class GeminiModel(ModelProvider):
    """A `ModelProvider` for Gemini. Its tool calls carry no ids, so the adapter makes them."""

    def __init__(
        self,
        spec: ModelSpec,
        transport: HttpTransport,
        key: Secret,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        if spec.provider is not Provider.GEMINI:
            raise ValueError(f"{spec.provider.value} does not use the Gemini protocol")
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
        model = quote(self._spec.model, safe="")
        headers = {"Content-Type": "application/json", "x-goog-api-key": self._key.reveal()}
        turn = sum(isinstance(message, AssistantMessage) for message in request.messages)
        body = _body(request, self._limit)
        if on_text is None:
            url = f"{BASE_URL}/{model}:generateContent"
            reply = await send_json(self._transport, url, headers, body)
            return _parse(reply, turn, self._limit)
        url = f"{BASE_URL}/{model}:streamGenerateContent?alt=sse"
        return await _stream(self._transport, url, headers, body, on_text, turn, self._limit)


def _body(request: ModelRequest, limit: int) -> JsonObject:
    body: JsonObject = {
        "systemInstruction": {"parts": [{"text": request.system}]},
        "contents": list(_contents(request.messages)),
        "generationConfig": {"maxOutputTokens": limit},
    }
    if request.tools:
        body["tools"] = [
            {
                "functionDeclarations": [
                    {"name": t.name, "description": t.description, "parameters": t.input_schema}
                    for t in request.tools
                ]
            }
        ]
    return body


def _contents(messages: tuple[Message, ...]) -> list[JsonObject]:
    names: dict[str, str] = {}  # Gemini matches a result to its call by name, not by id
    contents: list[JsonObject] = []
    for message in messages:
        match message:
            case UserMessage(text):
                contents.append({"role": "user", "parts": [{"text": text}]})
            case AssistantMessage(parts):
                wire: list[JsonObject] = []
                for part in parts:
                    if isinstance(part, TextPart):
                        wire.append({"text": part.text})
                    else:
                        names[part.id] = part.name
                        call: JsonObject = {"functionCall": {"name": part.name, "args": part.args}}
                        if part.signature is not None:
                            call["thoughtSignature"] = part.signature
                        wire.append(call)
                contents.append({"role": "model", "parts": list(wire)})
            case ToolResultsMessage(results):
                answers: list[JsonObject] = [
                    {
                        "functionResponse": {
                            "name": names[r.call_id],
                            "response": {("error" if r.is_error else "output"): r.content},
                        }
                    }
                    for r in results
                ]
                contents.append({"role": "user", "parts": list(answers)})
    return contents


def _parse(reply: str, turn: int, limit: int) -> ModelResponse:
    """Turns the reply text into a response; the message never repeats it."""
    try:
        parsed = _Reply.model_validate_json(reply)
    except ValidationError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    cut_off = parsed.candidates[0].finishReason == _CUT_OFF
    parts: list[Part] = []
    calls = 0
    for part in parsed.candidates[0].content.parts:
        if part.text:
            parts.append(TextPart(part.text))
        if part.functionCall and not cut_off:
            call = part.functionCall
            call_id = call.id or f"gemini-call-{turn}-{calls}"
            parts.append(ToolCall(call_id, call.name, call.args, signature=part.thoughtSignature))
            calls += 1
    usage = parsed.usageMetadata
    output_tokens = usage.candidatesTokenCount + usage.thoughtsTokenCount  # thinking is billed
    counts = Usage(usage.promptTokenCount, output_tokens)
    return ModelResponse(tuple(parts), counts, limit if cut_off else None)


class _StreamCandidate(BaseModel):
    content: _Content = _Content()
    finishReason: str | None = None


class _StreamUsage(BaseModel):
    promptTokenCount: int = 0
    candidatesTokenCount: int = 0
    thoughtsTokenCount: int = 0


class _StreamReply(BaseModel):
    candidates: list[_StreamCandidate] | None = None
    usageMetadata: _StreamUsage | None = None
    error: JsonValue | None = None


async def _stream(
    transport: HttpTransport,
    url: str,
    headers: dict[str, str],
    body: JsonObject,
    on_text: TextSink,
    turn: int,
    limit: int,
) -> ModelResponse:
    """Reads a streamed reply, handing over text as it comes; same response as `_parse`."""
    parts: list[Part] = []
    calls = 0
    usage = Usage(0, 0)
    finished = cut_off = False
    async with aclosing(stream_sse(transport, url, headers, body)) as events:
        async for payload in events:
            if not payload:
                continue
            try:
                reply = _StreamReply.model_validate_json(payload)
            except ValidationError:
                raise ModelError(
                    "malformed", "the provider's reply could not be understood"
                ) from None
            if reply.error is not None:
                raise ModelError("http", "the provider reported an error while replying")
            if reply.candidates is None and reply.usageMetadata is None:
                raise ModelError("malformed", "the provider's reply could not be understood")
            if reply.usageMetadata is not None:
                counts = reply.usageMetadata  # a running total: the last one is the answer
                usage = Usage(
                    counts.promptTokenCount, counts.candidatesTokenCount + counts.thoughtsTokenCount
                )
            for candidate in (reply.candidates or [])[:1]:
                for part in candidate.content.parts:
                    if part.text:
                        on_text(part.text)
                        previous = parts[-1] if parts else None
                        merged = (
                            previous.text + part.text if isinstance(previous, TextPart) else None
                        )
                        if merged is None:
                            parts.append(TextPart(part.text))
                        else:
                            parts[-1] = TextPart(merged)
                    if part.functionCall:
                        call = part.functionCall
                        call_id = call.id or f"gemini-call-{turn}-{calls}"
                        parts.append(
                            ToolCall(call_id, call.name, call.args, signature=part.thoughtSignature)
                        )
                        calls += 1
                finished = finished or candidate.finishReason is not None
                cut_off = cut_off or candidate.finishReason == _CUT_OFF
    if not finished:
        raise ModelError("malformed", "the provider's reply ended early")
    if cut_off:  # the finish reason may come after the call it cuts short
        parts = [part for part in parts if isinstance(part, TextPart)]
    return ModelResponse(tuple(parts), usage, limit if cut_off else None)
