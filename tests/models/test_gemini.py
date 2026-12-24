"""Acceptance tests for the Gemini adapter (docs/PLAN.md, MOD 1-4 and 7-10)."""

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.models import (
    AssistantMessage,
    ModelError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextPart,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.gemini import GeminiModel
from tests.support.transport import FixtureTransport, StreamingTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "gemini"
KEY = "AIza-test-0123456789abcdef"
URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent"

REQUEST = ModelRequest(
    system="Be brief.",
    messages=(
        UserMessage("Read a.txt"),
        AssistantMessage(
            (TextPart("checking"), ToolCall("gemini-call-0-0", "read_file", {"path": "a.txt"}))
        ),
        ToolResultsMessage((ToolResult("gemini-call-0-0", "file text", is_error=False),)),
        UserMessage("thanks"),
    ),
    tools=(
        ToolSpec(
            "read_file",
            "Reads a file",
            {"type": "object", "properties": {"path": {"type": "string"}}},
        ),
    ),
)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def model(transport: FixtureTransport, name: str = "gemini-test") -> GeminiModel:
    return GeminiModel(ModelSpec(Provider.GEMINI, name), transport, Secret(KEY))


def complete(transport: FixtureTransport, request: ModelRequest = REQUEST) -> ModelResponse:
    return asyncio.run(model(transport).complete(request))


# MOD 1 and 7


def test_mod_7_the_request_has_gemini_s_shape_and_the_key_only_in_the_header() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport)
    (sent,) = transport.sent
    assert sent.url == URL
    assert sent.body == json.loads(fixture("request_full.json"))
    assert sent.headers == {"Content-Type": "application/json", "x-goog-api-key": KEY}
    assert KEY not in sent.url
    assert KEY not in json.dumps(sent.body)


def test_mod_7_a_model_name_cannot_change_the_path_or_add_a_query() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    asyncio.run(model(transport, "evil/name?x=1#y").complete(REQUEST))
    parts = urlsplit(transport.sent[0].url)
    assert parts.path == "/v1beta/models/evil%2Fname%3Fx%3D1%23y:generateContent"
    assert parts.query == ""
    assert parts.fragment == ""


# MOD 2 and 9


def test_mod_9_a_text_reply_becomes_text_and_output_tokens_include_thinking() -> None:
    reply = complete(FixtureTransport(reply=fixture("reply_text.json")))
    assert reply == ModelResponse((TextPart("Hello!"),), Usage(12, 3 + 7))


# MOD 3 and 8


def test_mod_8_calls_without_ids_get_distinct_ids_that_repeat_for_the_same_reply() -> None:
    first = complete(FixtureTransport(reply=fixture("reply_tool_calls.json")))
    again = complete(FixtureTransport(reply=fixture("reply_tool_calls.json")))
    assert first == again
    assert first.parts == (
        TextPart("Let me look."),
        ToolCall("gemini-call-1-0", "read_file", {"path": "a.txt"}),
        ToolCall("gemini-call-1-1", "list_dir", {"path": "."}),
    )
    assert first.usage == Usage(40, 21)


def test_mod_8_a_later_turn_gets_other_ids_and_an_id_gemini_supplies_is_kept() -> None:
    later = ModelRequest(
        "s",
        (*REQUEST.messages, AssistantMessage((TextPart("done"),)), UserMessage("more")),
        (),
    )
    ids = [
        part.id
        for part in complete(FixtureTransport(reply=fixture("reply_tool_calls.json")), later).parts
        if isinstance(part, ToolCall)
    ]
    assert ids == ["gemini-call-2-0", "gemini-call-2-1"]

    supplied = json.loads(fixture("reply_tool_calls.json"))
    supplied["candidates"][0]["content"]["parts"][1]["functionCall"]["id"] = "from-gemini"
    parts = complete(FixtureTransport(reply=json.dumps(supplied))).parts
    assert [p.id for p in parts if isinstance(p, ToolCall)] == ["from-gemini", "gemini-call-1-1"]


def test_mod_8_each_result_goes_back_with_the_name_of_the_call_it_answers() -> None:
    asked = AssistantMessage(
        (
            ToolCall("gemini-call-0-0", "read_file", {"path": "a.txt"}),
            ToolCall("gemini-call-0-1", "list_dir", {"path": "."}),
        )
    )
    answered = ToolResultsMessage(
        (
            ToolResult("gemini-call-0-1", "a.txt b.txt", is_error=False),
            ToolResult("gemini-call-0-0", "no such file", is_error=True),
        )
    )
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, ModelRequest("s", (UserMessage("go"), asked, answered), ()))
    contents = transport.sent[0].body["contents"]
    assert isinstance(contents, list)
    assert contents[-1] == {
        "role": "user",
        "parts": [
            {"functionResponse": {"name": "list_dir", "response": {"output": "a.txt b.txt"}}},
            {"functionResponse": {"name": "read_file", "response": {"error": "no such file"}}},
        ],
    }


# MOD 4 and 10

BLOCKED = fixture("reply_blocked.json")
NO_USAGE = '{"candidates": [{"content": {"parts": [{"text": "hi"}]}}]}'
BAD_PART = json.dumps(  # a function call with no name
    {
        "candidates": [{"content": {"parts": [{"functionCall": {"args": {}}}]}}],
        "usageMetadata": {"promptTokenCount": 1},
    }
)


@pytest.mark.parametrize(
    ("status", "reply", "kind"),
    [
        (401, "{}", "auth"),
        (403, "{}", "auth"),
        (400, fixture("error_key_invalid.json"), "auth"),
        (400, "{}", "http"),
        (404, "{}", "http"),
        (429, "{}", "rate_limited"),
        (500, "oops", "http"),
        (302, "{}", "http"),
        (200, "this is not json", "malformed"),
        (200, BLOCKED, "malformed"),
        (200, NO_USAGE, "malformed"),
        (200, BAD_PART, "malformed"),
    ],
)
def test_mod_10_each_kind_of_failure_is_reported_by_its_kind(
    status: int, reply: str, kind: str
) -> None:
    with pytest.raises(ModelError) as caught:
        complete(FixtureTransport(status, reply))
    assert caught.value.kind == kind


def test_mod_4_a_server_that_cannot_be_reached_is_a_transport_error() -> None:
    with pytest.raises(ModelError) as caught:
        complete(FixtureTransport(fails=True))
    assert caught.value.kind == "transport"


@given(
    st.sampled_from([200, 400, 401, 429, 500]),
    st.text(alphabet='abcdefghijklmnopqrstuvwxyz0123456789 {}":,', min_size=12, max_size=60),
)
def test_mod_4_no_error_message_contains_the_provider_reply_or_the_key(
    status: int, echoed: str
) -> None:
    reply = f"provider says {echoed} and your key {KEY}"
    with pytest.raises(ModelError) as caught:
        complete(FixtureTransport(status, reply))
    assert KEY not in str(caught.value)
    assert reply not in str(caught.value)
    assert echoed not in str(caught.value)


def test_mod_7_a_provider_that_does_not_use_this_protocol_is_refused_up_front() -> None:
    with pytest.raises(ValueError, match="openai"):
        GeminiModel(ModelSpec(Provider.OPENAI, "m"), FixtureTransport(), Secret(KEY))


def test_mod_8_every_call_in_a_reply_gets_its_own_id_however_many_there_are() -> None:
    reply = json.loads(fixture("reply_tool_calls.json"))
    reply["candidates"][0]["content"]["parts"].append(
        {"functionCall": {"name": "read_file", "args": {"path": "b.txt"}}}
    )
    parts = complete(FixtureTransport(reply=json.dumps(reply))).parts
    ids = [part.id for part in parts if isinstance(part, ToolCall)]
    assert ids == ["gemini-call-1-0", "gemini-call-1-1", "gemini-call-1-2"]


# Gemini's thought signature must go back on the call it came with


def followup(first: ModelResponse) -> ModelRequest:
    calls = tuple(p for p in first.parts if isinstance(p, ToolCall))
    results = tuple(ToolResult(c.id, "ok", is_error=False) for c in calls)
    return ModelRequest(
        "s",
        (UserMessage("go"), AssistantMessage(first.parts), ToolResultsMessage(results)),
        (),
    )


def model_turn_parts(transport: FixtureTransport) -> object:
    contents = transport.sent[-1].body["contents"]
    assert isinstance(contents, list)
    turn = contents[1]
    assert isinstance(turn, dict)
    return turn["parts"]


def signed_first_reply(streamed: bool) -> ModelResponse:
    if streamed:
        lines = fixture("stream_signed_call.sse").splitlines()
        streaming = GeminiModel(
            ModelSpec(Provider.GEMINI, "gemini-test"), StreamingTransport(lines), Secret(KEY)
        )
        return asyncio.run(streaming.complete(REQUEST, lambda _: None))
    return complete(FixtureTransport(reply=fixture("reply_signed_call.json")))


@pytest.mark.parametrize("streamed", [False, True])
def test_mod_11_the_signature_goes_back_unchanged_on_the_call_part_it_came_with(
    streamed: bool,
) -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, followup(signed_first_reply(streamed)))
    assert model_turn_parts(transport) == [
        {"text": "Let me look."},
        {
            "functionCall": {"name": "read_file", "args": {"path": "a.txt"}},
            "thoughtSignature": "SIG-CALL-opaque==",
        },
        {"functionCall": {"name": "list_dir", "args": {"path": "."}}},
    ]


def test_mod_11_a_call_without_a_signature_is_sent_without_one() -> None:
    first = complete(FixtureTransport(reply=fixture("reply_tool_calls.json")))
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, followup(first))
    assert "thoughtSignature" not in json.dumps(transport.sent[0].body)
