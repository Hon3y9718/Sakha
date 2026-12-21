"""Google Gemini over HTTP (the generateContent API)."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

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
from agentos.models.http import HttpTransport, send_json

MAX_TOKENS = 4096  # the most reply one call may ask for: a cap on what a call can cost
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class _FunctionCall(BaseModel):
    id: str | None = None
    name: str
    args: JsonObject = {}


class _PartIn(BaseModel):
    text: str | None = None
    functionCall: _FunctionCall | None = None


class _Content(BaseModel):
    parts: list[_PartIn] = []


class _Candidate(BaseModel):
    content: _Content


class _UsageIn(BaseModel):
    promptTokenCount: int
    candidatesTokenCount: int = 0
    thoughtsTokenCount: int = 0


class _Reply(BaseModel):
    candidates: Annotated[list[_Candidate], Field(min_length=1)]
    usageMetadata: _UsageIn


class GeminiModel(ModelProvider):
    """A `ModelProvider` for Gemini. Its tool calls carry no ids, so the adapter makes them."""

    def __init__(self, spec: ModelSpec, transport: HttpTransport, key: Secret) -> None:
        if spec.provider is not Provider.GEMINI:
            raise ValueError(f"{spec.provider.value} does not use the Gemini protocol")
        self._spec = spec
        self._transport = transport
        self._key = key

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(self, request: ModelRequest) -> ModelResponse:
        url = f"{BASE_URL}/{quote(self._spec.model, safe='')}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": self._key.reveal()}
        reply = await send_json(self._transport, url, headers, _body(request))
        turn = sum(isinstance(message, AssistantMessage) for message in request.messages)
        return _parse(reply, turn)


def _body(request: ModelRequest) -> JsonObject:
    body: JsonObject = {
        "systemInstruction": {"parts": [{"text": request.system}]},
        "contents": list(_contents(request.messages)),
        "generationConfig": {"maxOutputTokens": MAX_TOKENS},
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
                        wire.append({"functionCall": {"name": part.name, "args": part.args}})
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


def _parse(reply: str, turn: int) -> ModelResponse:
    """Turns the reply text into a response; the message never repeats it."""
    try:
        parsed = _Reply.model_validate_json(reply)
    except ValidationError:
        raise ModelError("malformed", "the provider's reply could not be understood") from None
    parts: list[Part] = []
    calls = 0
    for part in parsed.candidates[0].content.parts:
        if part.text:
            parts.append(TextPart(part.text))
        if part.functionCall:
            call = part.functionCall
            call_id = call.id or f"gemini-call-{turn}-{calls}"
            parts.append(ToolCall(call_id, call.name, call.args))
            calls += 1
    usage = parsed.usageMetadata
    output_tokens = usage.candidatesTokenCount + usage.thoughtsTokenCount  # thinking is billed
    return ModelResponse(tuple(parts), Usage(usage.promptTokenCount, output_tokens))
