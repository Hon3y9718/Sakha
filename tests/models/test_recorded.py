"""The adapters against real replies recorded from the providers (docs/PLAN.md, REC 1 and 3).

The replies in `tests/fixtures/<provider>/recorded_*` were made by `scripts/record_fixtures.py`
on 2026-12-22: a plain question and a tool question to one model each, whole and streamed.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.models import (
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextPart,
    ToolCall,
    ToolSpec,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.gemini import GeminiModel
from agentos.models.http import HttpTransport
from agentos.models.openai_compatible import OpenAiCompatibleModel
from tests.support.transport import FixtureTransport, StreamingTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KEY = "sk-recorded-0123456789abcdef"
TEXT = ModelRequest("Answer briefly.", (UserMessage("Say exactly: Hello!"),), ())
TOOL = ModelRequest(
    "Use the tools.",
    (UserMessage("Read the file a.txt"),),
    (ToolSpec("read_file", "Reads a file", {"type": "object"}),),
)


@dataclass(frozen=True)
class Recorded:
    folder: str
    make: Callable[[HttpTransport], ModelProvider]


RECORDED = [
    Recorded(
        "openai",
        lambda t: OpenAiCompatibleModel(ModelSpec(Provider.OPENAI, "gpt-4.1-mini"), t, Secret(KEY)),
    ),
    Recorded(
        "together",
        lambda t: OpenAiCompatibleModel(
            ModelSpec(Provider.TOGETHER, "deepseek-ai/DeepSeek-V4.1-Flash"), t, Secret(KEY)
        ),
    ),
    Recorded(
        "gemini",
        lambda t: GeminiModel(ModelSpec(Provider.GEMINI, "gemini-2.5-flash"), t, Secret(KEY)),
    ),
]
EACH = pytest.mark.parametrize("recorded", RECORDED, ids=lambda r: r.folder)


def text(recorded: Recorded, name: str) -> str:
    return (FIXTURES / recorded.folder / name).read_text()


def whole(recorded: Recorded, name: str, request: ModelRequest) -> ModelResponse:
    model = recorded.make(FixtureTransport(reply=text(recorded, name)))
    return asyncio.run(model.complete(request))


def streamed(
    recorded: Recorded, name: str, request: ModelRequest
) -> tuple[ModelResponse, list[str]]:
    transport = StreamingTransport(text(recorded, name).splitlines())
    pieces: list[str] = []
    response = asyncio.run(recorded.make(transport).complete(request, pieces.append))
    return response, pieces


def said(response: ModelResponse) -> str:
    return "".join(part.text for part in response.parts if isinstance(part, TextPart))


def calls(response: ModelResponse) -> list[ToolCall]:
    return [part for part in response.parts if isinstance(part, ToolCall)]


@EACH
def test_rec_1_a_real_whole_answer_is_understood(recorded: Recorded) -> None:
    response = whole(recorded, "recorded_text.json", TEXT)
    assert "hello" in said(response).lower()
    assert response.usage.input_tokens > 0
    assert response.usage.output_tokens > 0


@EACH
def test_rec_1_a_real_whole_tool_call_is_understood(recorded: Recorded) -> None:
    response = whole(recorded, "recorded_tool_calls.json", TOOL)
    (call,) = calls(response)
    assert call.name == "read_file"
    assert "a.txt" in str(call.args["path"])
    assert call.id


@EACH
def test_rec_1_a_real_streamed_answer_arrives_in_pieces_that_add_up(recorded: Recorded) -> None:
    response, pieces = streamed(recorded, "recorded_stream_text.sse", TEXT)
    assert pieces
    assert "".join(pieces) == said(response)
    assert "hello" in said(response).lower()
    assert response.usage.input_tokens > 0


@EACH
def test_rec_1_a_real_streamed_tool_call_is_the_same_call_as_the_whole_one(
    recorded: Recorded,
) -> None:
    response, _ = streamed(recorded, "recorded_stream_tool_calls.sse", TOOL)
    (call,) = calls(response)
    (whole_call,) = calls(whole(recorded, "recorded_tool_calls.json", TOOL))
    assert (call.name, call.args) == (whole_call.name, whole_call.args)
    assert call.id


def test_rec_3_a_providers_thinking_text_is_not_shown_as_the_answer() -> None:
    together = next(r for r in RECORDED if r.folder == "together")
    raw = text(together, "recorded_stream_text.sse")
    assert "reasoning_content" in raw  # the real stream does carry thinking text
    response, pieces = streamed(together, "recorded_stream_text.sse", TEXT)
    assert "reasoning" not in said(response).lower()
    assert "".join(pieces) == said(response)
