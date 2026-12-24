"""Acceptance tests for the OpenAI-compatible adapter (docs/PLAN.md, MOD 1-5)."""

import asyncio
import json
from pathlib import Path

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
from agentos.models.openai_compatible import OpenAiCompatibleModel
from tests.support.transport import FixtureTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "openai"
KEY = "sk-test-0123456789abcdef"

REQUEST = ModelRequest(
    system="Be brief.",
    messages=(
        UserMessage("Read a.txt"),
        AssistantMessage(
            (TextPart("checking"), ToolCall("call_1", "read_file", {"path": "a.txt"}))
        ),
        ToolResultsMessage((ToolResult("call_1", "file text", is_error=False),)),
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

BASE_URLS = {
    Provider.OPENAI: "https://api.openai.com/v1",
    Provider.TOGETHER: "https://api.together.xyz/v1",
    Provider.GROQ: "https://api.groq.com/openai/v1",
    Provider.DEEPSEEK: "https://api.deepseek.com",
    Provider.QWEN: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    Provider.DEEPINFRA: "https://api.deepinfra.com/v1/openai",
    Provider.OLLAMA: "http://localhost:11434/v1",
}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def model(
    transport: FixtureTransport, provider: Provider = Provider.OPENAI, name: str = "gpt-test"
) -> OpenAiCompatibleModel:
    key = None if provider is Provider.OLLAMA else Secret(KEY)
    return OpenAiCompatibleModel(ModelSpec(provider, name), transport, key)


def complete(transport: FixtureTransport, request: ModelRequest = REQUEST) -> ModelResponse:
    return asyncio.run(model(transport).complete(request))


# MOD 1


def test_mod_1_the_request_has_the_documented_shape_and_the_key_only_in_the_header() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport)
    (sent,) = transport.sent
    assert sent.url == "https://api.openai.com/v1/chat/completions"
    assert sent.body == json.loads(fixture("request_full.json"))
    assert sent.headers == {"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"}
    assert KEY not in sent.url
    assert KEY not in json.dumps(sent.body)


# MOD 2


def test_mod_2_a_text_reply_becomes_text_and_token_counts() -> None:
    reply = complete(FixtureTransport(reply=fixture("reply_text.json")))
    assert reply == ModelResponse((TextPart("Hello!"),), Usage(12, 3))


# MOD 3


def test_mod_3_a_tool_call_reply_becomes_tool_calls_in_order_after_its_text() -> None:
    reply = complete(FixtureTransport(reply=fixture("reply_tool_calls.json")))
    assert reply == ModelResponse(
        (
            TextPart("Let me look."),
            ToolCall("call_a", "read_file", {"path": "a.txt"}),
            ToolCall("call_b", "list_dir", {"path": "."}),
        ),
        Usage(40, 21),
    )


# MOD 4

GOOD = fixture("reply_text.json")
BAD_ARGUMENTS = fixture("reply_tool_calls.json").replace('{\\"path\\": \\".\\"}', "not json")
ARGUMENTS_NOT_AN_OBJECT = fixture("reply_tool_calls.json").replace('{\\"path\\": \\".\\"}', "[1]")


@pytest.mark.parametrize(
    ("status", "reply", "kind"),
    [
        (401, "{}", "auth"),
        (403, "{}", "auth"),
        (429, "{}", "rate_limited"),
        (400, "{}", "http"),
        (500, "oops", "http"),
        (529, "{}", "http"),
        (200, "this is not json", "malformed"),
        (
            200,
            '{"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}',
            "malformed",
        ),
        (200, '{"choices": [{"message": {}}]}', "malformed"),
        (200, ARGUMENTS_NOT_AN_OBJECT, "malformed"),
    ],
)
def test_mod_4_each_kind_of_failure_is_reported_by_its_kind(
    status: int, reply: str, kind: str
) -> None:
    with pytest.raises(ModelError) as caught:
        complete(FixtureTransport(status, reply))
    assert caught.value.kind == kind


def test_code_12_a_reply_whose_tool_arguments_are_not_valid_json_marks_that_call_bad() -> None:
    response = complete(FixtureTransport(200, BAD_ARGUMENTS))
    good, bad = [p for p in response.parts if isinstance(p, ToolCall)]
    assert not good.bad_arguments
    assert good.args == {"path": "a.txt"}
    assert bad.bad_arguments
    assert bad.args == {}
    assert "not json" not in repr(response)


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


# MOD 5


@pytest.mark.parametrize("provider", list(BASE_URLS))
def test_mod_5_each_provider_is_called_at_its_own_address_and_ollama_sends_no_key(
    provider: Provider,
) -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    asyncio.run(model(transport, provider).complete(REQUEST))
    (sent,) = transport.sent
    assert sent.url == f"{BASE_URLS[provider]}/chat/completions"
    cap_field = "max_completion_tokens" if provider is Provider.OPENAI else "max_tokens"
    other_field = "max_tokens" if provider is Provider.OPENAI else "max_completion_tokens"
    assert sent.body[cap_field] == 4096
    assert other_field not in sent.body
    if provider is Provider.OLLAMA:
        assert "Authorization" not in sent.headers
    else:
        assert sent.headers["Authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize(
    ("provider", "key"),
    [(Provider.ANTHROPIC, KEY), (Provider.GEMINI, KEY), (Provider.OPENAI, None)],
)
def test_mod_5_a_provider_it_cannot_speak_for_or_a_missing_key_is_refused_up_front(
    provider: Provider, key: str | None
) -> None:
    secret = Secret(key) if key else None
    with pytest.raises(ValueError, match=provider.value):
        OpenAiCompatibleModel(ModelSpec(provider, "m"), FixtureTransport(), secret)


def test_mod_5_a_request_with_no_tools_leaves_the_tools_field_out() -> None:
    transport = FixtureTransport(reply=fixture("reply_text.json"))
    complete(transport, ModelRequest("Be brief.", (UserMessage("hi"),), ()))
    assert "tools" not in transport.sent[0].body


@pytest.mark.parametrize("status", [300, 302])
def test_mod_4_a_redirect_is_not_a_success(status: int) -> None:
    with pytest.raises(ModelError) as caught:
        complete(FixtureTransport(status, GOOD))
    assert caught.value.kind == "http"


def test_mod_3_a_reply_of_only_tool_calls_has_no_text_part() -> None:
    reply = json.loads(fixture("reply_tool_calls.json"))
    reply["choices"][0]["message"]["content"] = None
    parts = complete(FixtureTransport(reply=json.dumps(reply))).parts
    assert [type(part) for part in parts] == [ToolCall, ToolCall]
