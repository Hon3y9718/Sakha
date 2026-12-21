"""Acceptance tests for the Anthropic adapter (docs/PLAN.md, MOD 1-4 and 11-12)."""

import asyncio
import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonValue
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
from agentos.models.anthropic import AnthropicModel
from tests.support.transport import FixtureTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "anthropic"
KEY = "sk-ant-test-0123456789abcdef"

REQUEST = ModelRequest(
    system="Be brief.",
    messages=(
        UserMessage("Read a.txt"),
        AssistantMessage(
            (TextPart("checking"), ToolCall("toolu_1", "read_file", {"path": "a.txt"}))
        ),
        ToolResultsMessage((ToolResult("toolu_1", "file text", is_error=False),)),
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


def complete(transport: FixtureTransport, request: ModelRequest = REQUEST) -> ModelResponse:
    model = AnthropicModel(ModelSpec(Provider.ANTHROPIC, "claude-test"), transport, Secret(KEY))
    return asyncio.run(model.complete(request))


def sent_messages(request: ModelRequest) -> list[JsonValue]:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, request)
    messages = transport.sent[0].body["messages"]
    assert isinstance(messages, list)
    return messages


# MOD 1 and 11


def test_mod_11_the_request_has_anthropic_s_shape_and_the_key_only_in_the_header() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport)
    (sent,) = transport.sent
    assert sent.url == "https://api.anthropic.com/v1/messages"
    assert sent.body == json.loads(fixture("request_full.json"))
    assert sent.headers == {
        "Content-Type": "application/json",
        "x-api-key": KEY,
        "anthropic-version": "2023-06-01",
    }
    assert KEY not in sent.url
    assert KEY not in json.dumps(sent.body)


def test_mod_11_a_failed_call_is_marked_as_an_error_in_its_result() -> None:
    failed = ModelRequest(
        "s",
        (
            UserMessage("go"),
            AssistantMessage((ToolCall("toolu_1", "read_file", {}),)),
            ToolResultsMessage((ToolResult("toolu_1", "no such file", is_error=True),)),
        ),
        (),
    )
    assert sent_messages(failed)[-1] == {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "toolu_1",
                "content": "no such file",
                "is_error": True,
            }
        ],
    }


def test_mod_11_empty_text_is_left_out_because_anthropic_rejects_it() -> None:
    request = ModelRequest(
        "s",
        (
            UserMessage("go"),
            AssistantMessage((TextPart(""), ToolCall("toolu_1", "read_file", {}))),
        ),
        (),
    )
    assert sent_messages(request)[-1] == {
        "role": "assistant",
        "content": [{"type": "tool_use", "id": "toolu_1", "name": "read_file", "input": {}}],
    }


def test_mod_11_a_request_with_no_tools_leaves_the_tools_field_out() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, ModelRequest("Be brief.", (UserMessage("hi"),), ()))
    assert "tools" not in transport.sent[0].body


# MOD 2 and 12


def test_mod_12_a_text_reply_becomes_text_and_token_counts() -> None:
    reply = complete(FixtureTransport(reply=fixture("reply_text.json")))
    assert reply == ModelResponse((TextPart("Hello!"),), Usage(12, 3))


def test_mod_12_a_tool_call_reply_keeps_anthropic_s_ids_in_order_after_its_text() -> None:
    reply = complete(FixtureTransport(reply=fixture("reply_tool_calls.json")))
    assert reply == ModelResponse(
        (
            TextPart("Let me look."),
            ToolCall("toolu_a", "read_file", {"path": "a.txt"}),
            ToolCall("toolu_b", "list_dir", {"path": "."}),
        ),
        Usage(40, 21),
    )


# MOD 4

NO_USAGE = json.dumps({"content": [{"type": "text", "text": "hi"}]})
CALL_WITHOUT_NAME = json.dumps(
    {
        "content": [{"type": "tool_use", "id": "toolu_x", "input": {}}],
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
)


@pytest.mark.parametrize(
    ("status", "reply", "kind"),
    [
        (401, "{}", "auth"),
        (403, "{}", "auth"),
        (429, "{}", "rate_limited"),
        (400, "{}", "http"),
        (500, "oops", "http"),
        (529, "{}", "http"),
        (302, "{}", "http"),
        (200, "this is not json", "malformed"),
        (200, NO_USAGE, "malformed"),
        (200, CALL_WITHOUT_NAME, "malformed"),
    ],
)
def test_mod_4_each_kind_of_failure_is_reported_by_its_kind(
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


def test_mod_11_a_provider_that_does_not_use_this_protocol_is_refused_up_front() -> None:
    with pytest.raises(ValueError, match="openai"):
        AnthropicModel(ModelSpec(Provider.OPENAI, "m"), FixtureTransport(), Secret(KEY))


def test_mod_12_blocks_that_are_not_text_or_tool_calls_and_empty_text_are_ignored() -> None:
    reply = json.loads(fixture("reply_text.json"))
    reply["content"] = [
        {"type": "thinking", "thinking": "hmm", "text": "not for the user"},
        {"type": "text", "text": ""},
        {"type": "text", "text": "Hello!"},
    ]
    assert complete(FixtureTransport(reply=json.dumps(reply))).parts == (TextPart("Hello!"),)
