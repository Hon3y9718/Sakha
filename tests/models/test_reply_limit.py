"""Acceptance tests for the reply length limit in the adapters (docs/PLAN.md, CODE 10 and 11)."""

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import (
    ModelProvider,
    ModelRequest,
    ModelSpec,
    Provider,
    TextPart,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.anthropic import AnthropicModel
from agentos.models.gemini import GeminiModel
from agentos.models.http import HttpTransport
from agentos.models.openai_compatible import OpenAiCompatibleModel
from tests.support.streams import Call, anthropic_stream, gemini_stream, openai_stream
from tests.support.transport import FixtureTransport, StreamingTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KEY = "sk-test-0123456789abcdef"
REQUEST = ModelRequest("Be brief.", (UserMessage("hi"),), ())
LIMIT = 777


@dataclass(frozen=True)
class Wire:
    name: str
    folder: str
    field: str  # where the request body carries the limit
    stop_key: str  # the provider's field that says why the reply ended
    stop_cut: str  # and its value for a reply cut off at the limit
    half_call: Call  # a tool call as it looks when the reply was cut off in the middle of it
    make: Callable[[HttpTransport, int], ModelProvider]
    stream: Callable[..., list[str]]


def _make(
    adapter: type, provider: Provider, name: str
) -> Callable[[HttpTransport, int], ModelProvider]:
    return lambda transport, limit: adapter(
        ModelSpec(provider, name), transport, Secret(KEY), max_output_tokens=limit
    )


WIRES = [
    Wire(
        "openai",
        "openai",
        "max_completion_tokens",
        "finish_reason",
        "length",
        ("call_a", "read_file", ['{"path": "a.t']),
        _make(OpenAiCompatibleModel, Provider.OPENAI, "gpt-test"),
        openai_stream,
    ),
    Wire(
        "together",
        "openai",
        "max_tokens",
        "finish_reason",
        "length",
        ("call_a", "read_file", ['{"path": "a.t']),
        _make(OpenAiCompatibleModel, Provider.TOGETHER, "some/model"),
        openai_stream,
    ),
    Wire(
        "anthropic",
        "anthropic",
        "max_tokens",
        "stop_reason",
        "max_tokens",
        ("toolu_a", "read_file", ['{"path": "a.t']),
        _make(AnthropicModel, Provider.ANTHROPIC, "claude-test"),
        anthropic_stream,
    ),
    Wire(
        "gemini",
        "gemini",
        "maxOutputTokens",
        "finishReason",
        "MAX_TOKENS",
        ("", "read_file", ['{"path": "a.txt"}']),
        _make(GeminiModel, Provider.GEMINI, "gemini-test"),
        gemini_stream,
    ),
]
EACH = pytest.mark.parametrize("wire", WIRES, ids=lambda wire: wire.name)


def sent_limit(body: JsonObject, field: str) -> JsonValue:
    holder = body.get("generationConfig", body)
    assert isinstance(holder, dict)
    return holder[field]


def whole_reply(wire: Wire) -> str:
    return (FIXTURES / wire.folder / "reply_tool_calls.json").read_text()


def cut_off(wire: Wire, text: str) -> str:
    """The same reply with the provider saying it stopped at the limit."""
    return re.sub(rf'("{wire.stop_key}":\s*)"\w+"', rf'\1"{wire.stop_cut}"', text)


@EACH
def test_code_10_the_request_carries_the_configured_limit(wire: Wire) -> None:
    transport = FixtureTransport(reply=whole_reply(wire))
    asyncio.run(wire.make(transport, LIMIT).complete(REQUEST))
    assert sent_limit(transport.sent[0].body, wire.field) == LIMIT


@EACH
def test_code_10_a_streamed_request_carries_the_configured_limit(wire: Wire) -> None:
    transport = StreamingTransport(wire.stream(["hi"]))
    asyncio.run(wire.make(transport, LIMIT).complete(REQUEST, lambda _piece: None))
    assert sent_limit(transport.sent[0].body, wire.field) == LIMIT


@EACH
def test_code_11_a_whole_reply_cut_off_keeps_its_text_drops_its_calls_and_names_the_limit(
    wire: Wire,
) -> None:
    reply = cut_off(wire, whole_reply(wire))
    response = asyncio.run(wire.make(FixtureTransport(reply=reply), LIMIT).complete(REQUEST))
    assert response.cut_off_at == LIMIT
    assert response.parts == (TextPart("Let me look."),)


@EACH
def test_code_11_a_streamed_reply_cut_off_in_a_call_keeps_the_text_and_is_not_malformed(
    wire: Wire,
) -> None:
    lines = [cut_off(wire, line) for line in wire.stream(["Let me ", "look."], [wire.half_call])]
    model = wire.make(StreamingTransport(lines), LIMIT)
    response = asyncio.run(model.complete(REQUEST, lambda _piece: None))
    assert response.cut_off_at == LIMIT
    assert response.parts == (TextPart("Let me look."),)


@EACH
def test_code_11_a_reply_that_ended_normally_is_not_marked_cut_off(wire: Wire) -> None:
    model = wire.make(FixtureTransport(reply=whole_reply(wire)), LIMIT)
    assert asyncio.run(model.complete(REQUEST)).cut_off_at is None
