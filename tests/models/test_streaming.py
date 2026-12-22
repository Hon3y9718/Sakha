"""Acceptance tests for the three adapters streaming a reply (docs/PLAN.md, STM 4 to 12)."""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.models import (
    ModelError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextPart,
    ToolCall,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Secret
from agentos.models.anthropic import AnthropicModel
from agentos.models.gemini import GeminiModel
from agentos.models.http import HttpTransport
from agentos.models.openai_compatible import OpenAiCompatibleModel
from tests.support.transport import FixtureTransport, StreamingTransport, sse

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KEY = "sk-test-0123456789abcdef"
REQUEST = ModelRequest("Be brief.", (UserMessage("hi"),), ())
type Call = tuple[str, str, list[str]]  # id, name, the arguments text cut into pieces
type Event = dict[str, object]


def d(**fields: object) -> str:
    return json.dumps(fields, separators=(",", ":"))


def openai_stream(
    pieces: Sequence[str] = (),
    calls: Sequence[Call] = (),
    usage: tuple[int, int] | None = (12, 3),
    finished: bool = True,
    done: bool | None = None,
) -> list[str]:
    def chunk(delta: Event, finish: str | None = None) -> str:
        return d(choices=[{"index": 0, "delta": delta, "finish_reason": finish}])

    events = [chunk({"role": "assistant", "content": ""})]
    events += [chunk({"content": piece}) for piece in pieces]
    for index, (call_id, name, args) in enumerate(calls):
        first, *rest = args or [""]
        function: Event = {"name": name, "arguments": first}
        events.append(
            chunk(
                {
                    "tool_calls": [
                        {"index": index, "id": call_id, "type": "function", "function": function}
                    ]
                }
            )
        )
        events += [
            chunk({"tool_calls": [{"index": index, "function": {"arguments": piece}}]})
            for piece in rest
        ]
    if finished:
        events.append(chunk({}, "tool_calls" if calls else "stop"))
    if usage:
        events.append(
            d(choices=[], usage={"prompt_tokens": usage[0], "completion_tokens": usage[1]})
        )
    return sse(*events, done=finished if done is None else done)


def gemini_stream(
    pieces: Sequence[str] = (),
    calls: Sequence[Call] = (),
    usage: tuple[int, int] | None = (12, 3),
    finished: bool = True,
) -> list[str]:
    def event(parts: list[Event], finish: bool = False) -> str:
        candidate: Event = {"content": {"role": "model", "parts": parts}, "index": 0}
        if finish:
            candidate["finishReason"] = "STOP"
        body: Event = {"candidates": [candidate]}
        if usage:
            body["usageMetadata"] = {
                "promptTokenCount": usage[0],
                "candidatesTokenCount": usage[1],
            }
        return json.dumps(body)

    parts: list[Event] = []
    for piece in pieces:
        parts.append({"text": piece})
    for _call_id, name, args in calls:
        parts.append({"functionCall": {"name": name, "args": json.loads("".join(args))}})
    events = [event([part]) for part in parts[:-1]] + [event(parts[-1:], finished)] if parts else []
    return sse(*events)


def anthropic_stream(
    pieces: Sequence[str] = (),
    calls: Sequence[Call] = (),
    usage: tuple[int, int] | None = (12, 3),
    finished: bool = True,
) -> list[str]:
    inp, out = usage or (0, 0)
    events: list[Event] = [
        {"type": "message_start", "message": {"usage": {"input_tokens": inp, "output_tokens": 1}}}
    ]
    index = 0
    if pieces:
        events.append(
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            }
        )
        for piece in pieces:
            events.append(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": piece},
                }
            )
        events.append({"type": "content_block_stop", "index": 0})
        index = 1
    for call_id, name, args in calls:
        block: Event = {"type": "tool_use", "id": call_id, "name": name, "input": {}}
        events.append({"type": "content_block_start", "index": index, "content_block": block})
        for piece in args:
            events.append(
                {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": piece},
                }
            )
        events.append({"type": "content_block_stop", "index": index})
        index += 1
    events.append(
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": out},
        }
    )
    if finished:
        events.append({"type": "message_stop"})
    return sse(*(json.dumps(event) for event in events))


@dataclass(frozen=True)
class Wire:
    name: str
    model: str
    fixtures: Path
    make: Callable[[HttpTransport], ModelProvider]
    stream: Callable[..., list[str]]
    error_event: str
    call_id: str


WIRES = [
    Wire(
        "openai",
        "openai:gpt-test",
        FIXTURES / "openai",
        lambda t: OpenAiCompatibleModel(ModelSpec(Provider.OPENAI, "gpt-test"), t, Secret(KEY)),
        openai_stream,
        d(error={"message": "overloaded sk-LEAK"}),
        "call_a",
    ),
    Wire(
        "gemini",
        "gemini:gemini-test",
        FIXTURES / "gemini",
        lambda t: GeminiModel(ModelSpec(Provider.GEMINI, "gemini-test"), t, Secret(KEY)),
        gemini_stream,
        d(error={"code": 503, "message": "overloaded sk-LEAK"}),
        "gemini-call-0-0",
    ),
    Wire(
        "anthropic",
        "anthropic:claude-test",
        FIXTURES / "anthropic",
        lambda t: AnthropicModel(ModelSpec(Provider.ANTHROPIC, "claude-test"), t, Secret(KEY)),
        anthropic_stream,
        d(type="error", error={"type": "overloaded_error", "message": "overloaded sk-LEAK"}),
        "toolu_a",
    ),
]
EACH = pytest.mark.parametrize("wire", WIRES, ids=lambda wire: wire.name)


def lines_of(wire: Wire, name: str) -> list[str]:
    return (wire.fixtures / name).read_text().splitlines()


def streamed(
    wire: Wire, lines: list[str], request: ModelRequest = REQUEST, **kind: object
) -> tuple[ModelResponse, list[str], StreamingTransport]:
    """Runs one streamed call; gives the response, the pieces handed over, and the transport."""
    transport = StreamingTransport(lines, **kind)  # type: ignore[arg-type]
    pieces: list[str] = []
    model = wire.make(transport)
    response = asyncio.run(model.complete(request, pieces.append))
    return response, pieces, transport


def whole(wire: Wire, name: str) -> ModelResponse:
    transport = FixtureTransport(reply=(wire.fixtures / name).read_text())
    return asyncio.run(wire.make(transport).complete(REQUEST))


def fails(wire: Wire, lines: list[str], **kind: object) -> tuple[ModelError, list[str]]:
    transport = StreamingTransport(lines, **kind)  # type: ignore[arg-type]
    pieces: list[str] = []
    with pytest.raises(ModelError) as caught:
        asyncio.run(wire.make(transport).complete(REQUEST, pieces.append))
    return caught.value, pieces


# STM 4: the text is handed over as it arrives


@EACH
def test_stm_4_each_piece_of_text_is_handed_over_in_order_and_none_is_empty(wire: Wire) -> None:
    _, pieces, _ = streamed(wire, lines_of(wire, "stream_text.sse"))
    assert pieces == ["Hel", "lo!"]
    _, pieces, _ = streamed(wire, lines_of(wire, "stream_tool_calls.sse"))
    assert pieces == ["Let me ", "look."]


@EACH
def test_stm_4_without_a_listener_the_whole_reply_path_is_used_as_before(wire: Wire) -> None:
    response = whole(wire, "reply_text.json")
    assert response.parts == (TextPart("Hello!"),)


# STM 5: a streamed reply gives the same response


@EACH
def test_stm_5_a_streamed_reply_is_the_same_response_as_the_whole_reply(wire: Wire) -> None:
    for streamed_name, whole_name in (
        ("stream_text.sse", "reply_text.json"),
        ("stream_tool_calls.sse", "reply_tool_calls.json"),
    ):
        response, _, _ = streamed(wire, lines_of(wire, streamed_name))
        assert response == whole(wire, whole_name), (wire.name, streamed_name)


@EACH
def test_stm_5_the_pieces_joined_are_the_text_of_the_response(wire: Wire) -> None:
    response, pieces, _ = streamed(wire, lines_of(wire, "stream_tool_calls.sse"))
    assert "".join(pieces) == "".join(p.text for p in response.parts if isinstance(p, TextPart))


# STM 6: tool calls put together from pieces


@EACH
def test_stm_6_tool_arguments_cut_at_any_position_make_the_same_call(wire: Wire) -> None:
    args = '{"path": "a b.txt", "n": 12, "deep": {"k": [1, 2]}}'
    expected = (ToolCall(wire.call_id, "read_file", json.loads(args)),)
    for cut in range(len(args) + 1):
        calls: list[Call] = [(wire.call_id, "read_file", [args[:cut], args[cut:]])]
        response, _, _ = streamed(wire, wire.stream(calls=calls))
        assert response.parts == expected, (wire.name, cut)


@EACH
def test_stm_6_several_calls_and_text_before_them_keep_their_order(wire: Wire) -> None:
    calls: list[Call] = [
        ("call_a", "read_file", ['{"path":', ' "a.txt"}']),
        ("call_b", "list_dir", ['{"path": "."}']),
    ]
    response, _, _ = streamed(wire, wire.stream(pieces=["Let me ", "look."], calls=calls))
    names = [p.name if isinstance(p, ToolCall) else "text" for p in response.parts]
    assert names == ["text", "read_file", "list_dir"]


@EACH
def test_stm_6_a_call_with_no_arguments_has_an_empty_argument_object(wire: Wire) -> None:
    response, _, _ = streamed(wire, wire.stream(calls=[("call_a", "list_dir", ["{}"])]))
    assert [p.args for p in response.parts if isinstance(p, ToolCall)] == [{}]


def test_stm_6_openai_and_anthropic_calls_that_send_no_argument_text_get_an_empty_object() -> None:
    for wire in (WIRES[0], WIRES[2]):
        response, _, _ = streamed(wire, wire.stream(calls=[("call_a", "list_dir", [])]))
        assert [p.args for p in response.parts if isinstance(p, ToolCall)] == [{}], wire.name


# STM 7: usage


def test_stm_7_openai_takes_usage_from_the_last_chunk_and_zeros_when_there_is_none() -> None:
    wire = WIRES[0]
    assert streamed(wire, openai_stream(["a"], usage=(40, 21)))[0].usage == Usage(40, 21)
    assert streamed(wire, openai_stream(["a"], usage=None))[0].usage == Usage(0, 0)


def test_stm_7_gemini_takes_the_last_running_total_and_counts_thinking() -> None:
    lines = lines_of(WIRES[1], "stream_text.sse")
    assert streamed(WIRES[1], lines)[0].usage == Usage(12, 10)


def test_stm_7_anthropic_takes_input_from_the_start_and_output_from_the_last_delta() -> None:
    assert streamed(WIRES[2], anthropic_stream(["a"], usage=(40, 21)))[0].usage == Usage(40, 21)


# STM 8: the request


@EACH
def test_stm_8_the_request_differs_from_the_whole_reply_request_only_as_streaming_needs(
    wire: Wire,
) -> None:
    plain = FixtureTransport(reply=(wire.fixtures / "reply_text.json").read_text())
    asyncio.run(wire.make(plain).complete(REQUEST))
    _, _, transport = streamed(wire, lines_of(wire, "stream_text.sse"))
    (normal,), (live,) = plain.sent, transport.sent
    assert dict(live.headers) == dict(normal.headers)
    extra: dict[str, set[str]] = {
        "openai": {"stream", "stream_options"},
        "gemini": set(),
        "anthropic": {"stream"},
    }
    assert {k: v for k, v in live.body.items() if k not in extra[wire.name]} == normal.body
    if wire.name == "gemini":
        assert live.url == normal.url.replace(":generateContent", ":streamGenerateContent?alt=sse")
    else:
        assert live.url == normal.url
    assert live.body.get("stream") is (None if wire.name == "gemini" else True)
    if wire.name == "openai":
        assert live.body["stream_options"] == {"include_usage": True}
    assert KEY not in live.url
    assert KEY not in json.dumps(live.body)


@EACH
def test_stm_8_the_key_is_in_the_same_header_as_for_a_whole_reply(wire: Wire) -> None:
    _, _, transport = streamed(wire, lines_of(wire, "stream_text.sse"))
    assert KEY in "".join(transport.sent[0].headers.values())


# STM 9: a reply that stops short


@EACH
def test_stm_9_a_reply_that_ends_before_its_finish_marker_is_malformed_but_the_text_stays_given(
    wire: Wire,
) -> None:
    error, pieces = fails(wire, wire.stream(pieces=["Hel", "lo"], finished=False))
    assert error.kind == "malformed"
    assert pieces == ["Hel", "lo"]


@EACH
def test_stm_9_a_stream_with_no_events_at_all_is_malformed(wire: Wire) -> None:
    assert fails(wire, [])[0].kind == "malformed"


# STM 10: errors inside the stream


@EACH
def test_stm_10_an_error_event_is_a_model_error_that_does_not_repeat_its_text(wire: Wire) -> None:
    lines = wire.stream(pieces=["Hel"])[:2] + sse(wire.error_event)
    error, _ = fails(wire, lines)
    assert error.kind == "http"
    assert "sk-LEAK" not in str(error)
    assert "overloaded" not in str(error)


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("authentication_error", "auth"), ("rate_limit_error", "rate_limited"), ("api_error", "http")],
)
def test_stm_10_anthropic_error_types_map_to_the_matching_kind(kind: str, expected: str) -> None:
    event = d(type="error", error={"type": kind, "message": "text"})
    assert fails(WIRES[2], sse(event))[0].kind == expected


@EACH
@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (429, "rate_limited"), (500, "http")])
def test_stm_10_a_failed_status_is_the_same_error_as_for_a_whole_reply(
    wire: Wire, status: int, kind: str
) -> None:
    assert fails(wire, ["provider words sk-LEAK"], status=status)[0].kind == kind


@EACH
def test_stm_10_a_connection_that_drops_part_way_is_a_transport_error_and_text_stays_given(
    wire: Wire,
) -> None:
    lines = wire.stream(pieces=["Hel", "lo"])
    second = next(number for number, line in enumerate(lines) if '"lo"' in line)
    error, pieces = fails(wire, lines, fail_after=second)
    assert error.kind == "transport"
    assert pieces == ["Hel"]


# STM 11: events that make no sense


@EACH
@pytest.mark.parametrize("payload", ["this is not json", "[1, 2]", '"a string"', "{}"])
def test_stm_11_an_event_that_is_not_what_it_should_be_is_malformed_without_repeating_it(
    wire: Wire, payload: str
) -> None:
    lines = wire.stream(pieces=["Hel"])[:2] + sse(payload) + wire.stream(pieces=["lo"])
    error, _ = fails(wire, lines)
    assert error.kind == "malformed"
    assert payload not in str(error) or payload == "{}"


@EACH
def test_stm_11_tool_arguments_that_are_not_an_object_are_malformed(wire: Wire) -> None:
    assert fails(wire, wire.stream(calls=[("call_a", "read_file", ["[1, 2]"])]))[0].kind == (
        "malformed"
    )


def test_stm_11_openai_and_anthropic_arguments_that_are_not_valid_json_are_malformed() -> None:
    for wire in (WIRES[0], WIRES[2]):
        error, _ = fails(wire, wire.stream(calls=[("call_a", "read_file", ['{"path": '])]))
        assert error.kind == "malformed", wire.name
        assert '{"path"' not in str(error)


def test_stm_11_an_openai_call_with_no_id_or_no_name_is_malformed() -> None:
    nameless = sse(
        d(
            choices=[
                {
                    "index": 0,
                    "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]},
                }
            ]
        ),
        d(choices=[{"index": 0, "delta": {"content": ""}, "finish_reason": "tool_calls"}]),
        done=True,
    )
    assert fails(WIRES[0], nameless)[0].kind == "malformed"


# STM 12: cancelling


@EACH
def test_stm_12_cancelling_mid_stream_closes_the_connection_and_leaves_nothing_running(
    wire: Wire,
) -> None:
    lines = wire.stream(pieces=["Hel", "lo", " there"])
    transport = StreamingTransport(lines, pause_after=4)

    async def go() -> None:
        pieces: list[str] = []
        work = asyncio.create_task(wire.make(transport).complete(REQUEST, pieces.append))
        for _ in range(200):
            if transport.delivered >= 4:
                break
            await asyncio.sleep(0.01)
        assert transport.opened == 1
        assert transport.closed == 0
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert transport.closed == 1

    asyncio.run(go())


# More of STM 4 to 12: the edges


@EACH
def test_stm_4_an_empty_event_in_the_middle_of_a_stream_is_ignored(wire: Wire) -> None:
    full = wire.stream(pieces=["Hel", "lo!"])
    with_gap = [*full[:2], *sse(""), *full[2:]]
    assert streamed(wire, with_gap)[:2] == streamed(wire, full)[:2]


def test_stm_9_openai_is_finished_by_its_finish_reason_alone_or_by_done_alone() -> None:
    wire = WIRES[0]
    no_done = streamed(wire, openai_stream(["Hi"], usage=None, done=False))[0]
    assert no_done.parts == (TextPart("Hi"),)
    only_done = streamed(wire, openai_stream(["Hi"], usage=None, finished=False, done=True))[0]
    assert only_done.parts == (TextPart("Hi"),)


def test_stm_11_an_openai_call_with_only_an_id_or_only_a_name_is_malformed() -> None:
    def one(function: Event, call_id: str | None) -> list[str]:
        call: Event = {"index": 0, "function": function}
        if call_id:
            call["id"] = call_id
        return sse(
            d(choices=[{"index": 0, "delta": {"tool_calls": [call]}}]),
            d(choices=[{"index": 0, "delta": {"content": ""}, "finish_reason": "tool_calls"}]),
            done=True,
        )

    assert fails(WIRES[0], one({"arguments": "{}"}, "call_a"))[0].kind == "malformed"
    assert fails(WIRES[0], one({"name": "read_file", "arguments": "{}"}, None))[0].kind == (
        "malformed"
    )


def test_stm_7_gemini_with_no_usage_at_all_has_zero_tokens() -> None:
    response, _, _ = streamed(WIRES[1], gemini_stream(["Hi"], usage=None))
    assert response.usage == Usage(0, 0)


def test_stm_6_gemini_numbers_its_calls_one_after_another() -> None:
    calls: list[Call] = [
        ("x", "list_dir", ["{}"]),
        ("y", "list_dir", ["{}"]),
        ("z", "list_dir", ["{}"]),
    ]
    response, _, _ = streamed(WIRES[1], gemini_stream(calls=calls))
    assert [p.id for p in response.parts if isinstance(p, ToolCall)] == [
        "gemini-call-0-0",
        "gemini-call-0-1",
        "gemini-call-0-2",
    ]


def test_stm_4_gemini_hands_over_only_the_first_candidate() -> None:
    both = d(
        candidates=[
            {"content": {"role": "model", "parts": [{"text": "first"}]}, "finishReason": "STOP"},
            {"content": {"role": "model", "parts": [{"text": "second"}]}, "finishReason": "STOP"},
        ]
    )
    response, pieces, _ = streamed(WIRES[1], sse(both))
    assert pieces == ["first"]
    assert response.parts == (TextPart("first"),)


def anthropic_events(*events: Event) -> list[str]:
    return sse(*(json.dumps(event) for event in events))


START: Event = {"type": "message_start", "message": {"usage": {"input_tokens": 5}}}
STOP: Event = {"type": "message_stop"}


@pytest.mark.parametrize(
    "event",
    [
        {"type": "content_block_start"},
        {"type": "content_block_start", "index": 0},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "x"}},
        {"type": "content_block_delta", "index": 3, "delta": {"type": "text_delta", "text": "x"}},
        {"type": "message_start"},
        {"type": "message_delta"},
    ],
)
def test_stm_11_anthropic_events_missing_what_they_need_are_malformed(event: Event) -> None:
    assert fails(WIRES[2], anthropic_events(START, event, STOP))[0].kind == "malformed"


def test_stm_11_anthropic_tool_use_blocks_need_both_an_id_and_a_name() -> None:
    for block in ({"type": "tool_use", "name": "read_file"}, {"type": "tool_use", "id": "t1"}):
        events = anthropic_events(
            START, {"type": "content_block_start", "index": 0, "content_block": block}, STOP
        )
        assert fails(WIRES[2], events)[0].kind == "malformed", block


def test_stm_4_anthropic_text_that_arrives_with_the_block_start_is_handed_over_too() -> None:
    events = anthropic_events(
        START,
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": "Hi"},
        },
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "!"}},
        STOP,
    )
    response, pieces, _ = streamed(WIRES[2], events)
    assert pieces == ["Hi", "!"]
    assert response.parts == (TextPart("Hi!"),)


def test_stm_4_anthropic_ignores_thinking_and_other_kinds_of_delta() -> None:
    events = anthropic_events(
        START,
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "text": "hmm"},
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "Answer"},
        },
        STOP,
    )
    response, pieces, _ = streamed(WIRES[2], events)
    assert pieces == ["Answer"]
    assert response.parts == (TextPart("Answer"),)


def test_stm_10_an_anthropic_error_event_with_no_details_is_an_http_error() -> None:
    assert fails(WIRES[2], anthropic_events(START, {"type": "error"}))[0].kind == "http"


def test_stm_7_anthropic_without_a_start_event_has_zero_input_tokens() -> None:
    events = anthropic_events(
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        {"type": "message_delta", "usage": {"output_tokens": 4}},
        STOP,
    )
    assert streamed(WIRES[2], events)[0].usage == Usage(0, 4)
