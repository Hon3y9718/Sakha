"""Acceptance tests for server-sent events and the streamed request (docs/PLAN.md, STM 2 and 3)."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.models import ModelError
from agentos.models.sse import MAX_EVENT_CHARS, MAX_STREAM_CHARS, sse_events, stream_sse
from tests.support.transport import StreamingTransport, sse


async def lines_of(lines: list[str]) -> AsyncIterator[str]:
    for line in lines:
        yield line


def events(lines: list[str]) -> list[str]:
    async def collect() -> list[str]:
        return [event async for event in sse_events(lines_of(lines))]

    return asyncio.run(collect())


# STM 2: reading events


def test_stm_2_each_data_line_is_an_event_ended_by_a_blank_line() -> None:
    assert events(["data: one", "", "data: two", ""]) == ["one", "two"]


def test_stm_2_several_data_lines_in_one_event_are_joined_with_a_newline() -> None:
    assert events(["data: a", "data: b", "data:c", ""]) == ["a\nb\nc"]


def test_stm_2_only_one_space_after_the_colon_is_dropped() -> None:
    assert events(["data:  two spaces", "", "data:none", ""]) == [" two spaces", "none"]


def test_stm_2_comments_and_other_fields_are_ignored() -> None:
    lines = [": keep-alive", "event: message", "id: 7", "retry: 3000", "data: x", "unknown: y", ""]
    assert events(lines) == ["x"]


def test_stm_2_a_blank_line_with_nothing_before_it_is_not_an_event() -> None:
    assert events(["", "", ": only a comment", "", "event: lonely", ""]) == []


def test_stm_2_a_line_ending_with_a_carriage_return_is_accepted() -> None:
    assert events(["data: one\r", "\r", "data: two\r", ""]) == ["one", "two"]


def test_stm_2_the_last_event_is_delivered_even_without_the_blank_line_after_it() -> None:
    assert events(["data: one", "", "data: last"]) == ["one", "last"]


def test_stm_2_an_empty_data_line_is_an_empty_event() -> None:
    assert events(["data:", ""]) == [""]


def test_stm_2_an_event_over_the_limit_is_malformed() -> None:
    big = "x" * (MAX_EVENT_CHARS // 2 + 1)
    with pytest.raises(ModelError) as caught:
        events([f"data: {big}", f"data: {big}", ""])
    assert caught.value.kind == "malformed"
    assert events([f"data: {'x' * (MAX_EVENT_CHARS - 10)}", ""]) != []


def test_stm_2_a_stream_over_the_limit_is_malformed() -> None:
    piece = "y" * (MAX_EVENT_CHARS - 10)
    count = MAX_STREAM_CHARS // len(piece) + 2
    lines = [line for _ in range(count) for line in (f"data: {piece}", "")]
    with pytest.raises(ModelError) as caught:
        events(lines)
    assert caught.value.kind == "malformed"
    assert "yyyy" not in str(caught.value)


payloads = st.lists(
    st.text(alphabet=st.characters(blacklist_characters="\r\n"), max_size=30),
    min_size=1,
    max_size=4,
)
noise = st.sampled_from([": comment", "event: update", "id: 9", "retry: 10", "other: field"])


@given(st.lists(st.tuples(payloads, st.lists(noise, max_size=2), st.booleans()), max_size=6))
def test_stm_2_events_written_with_any_mix_of_comments_and_line_endings_come_back_unchanged(
    written: list[tuple[list[str], list[str]], bool],  # type: ignore[type-arg]
) -> None:
    lines: list[str] = []
    expected: list[str] = []
    for data, extras, crlf in written:  # type: ignore[misc]
        ending = "\r" if crlf else ""
        lines += [f"{extra}{ending}" for extra in extras]
        lines += [f"data: {item}{ending}" for item in data]
        lines.append(ending)
        expected.append("\n".join(data))
    assert events(lines) == expected


# STM 3: the streamed request


def stream(transport: StreamingTransport) -> list[str]:
    async def collect() -> list[str]:
        return [
            e
            async for e in stream_sse(transport, "https://api.example.com/s", {"K": "v"}, {"a": 1})
        ]

    return asyncio.run(collect())


def test_stm_3_the_payloads_of_a_good_reply_come_back_and_the_request_is_what_was_given() -> None:
    transport = StreamingTransport(sse("one", "two"))
    assert stream(transport) == ["one", "two"]
    (sent,) = transport.sent
    assert (sent.url, dict(sent.headers), sent.body) == (
        "https://api.example.com/s",
        {"K": "v"},
        {"a": 1},
    )
    assert (transport.opened, transport.closed) == (1, 1)


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "auth"), (403, "auth"), (429, "rate_limited"), (500, "http"), (404, "http")],
)
def test_stm_3_an_error_status_becomes_the_same_kind_of_model_error_as_a_whole_reply(
    status: int, kind: str
) -> None:
    transport = StreamingTransport(["secret provider text with sk-LEAK"], status=status)
    with pytest.raises(ModelError) as caught:
        stream(transport)
    assert caught.value.kind == kind
    assert "sk-LEAK" not in str(caught.value)
    assert transport.closed == 1


def test_stm_3_gemini_says_a_bad_key_with_a_400_and_that_is_an_auth_error() -> None:
    transport = StreamingTransport(['{"error": {"details": [{"reason": "API_KEY_INVALID"}]}}'], 400)
    with pytest.raises(ModelError) as caught:
        stream(transport)
    assert caught.value.kind == "auth"


def test_stm_3_no_connection_and_a_drop_part_way_are_transport_errors() -> None:
    with pytest.raises(ModelError) as caught:
        stream(StreamingTransport([], fails_to_connect=True))
    assert caught.value.kind == "transport"
    dropping = StreamingTransport(sse("one", "two"), fail_after=2)
    with pytest.raises(ModelError) as caught:
        stream(dropping)
    assert caught.value.kind == "transport"
    assert dropping.closed == 1


def test_stm_3_a_caller_that_stops_early_closes_the_connection() -> None:
    transport = StreamingTransport(sse("one", "two", "three"))

    async def go() -> None:
        events_ = stream_sse(transport, "https://x.example/s", {}, {})
        assert await anext(events_) == "one"
        await events_.aclose()  # type: ignore[attr-defined]

    asyncio.run(go())
    assert transport.closed == 1


# STM 2 and 3: the edges of the limits


def test_stm_2_an_event_of_exactly_the_limit_is_fine_and_one_more_character_is_not() -> None:
    assert len(events([f"data:{'x' * MAX_EVENT_CHARS}", ""])[0]) == MAX_EVENT_CHARS
    with pytest.raises(ModelError):
        events([f"data:{'x' * (MAX_EVENT_CHARS + 1)}", ""])
    half = "y" * (MAX_EVENT_CHARS // 2)
    assert events([f"data:{half}", f"data:{half}", ""])
    with pytest.raises(ModelError):
        events([f"data:{half}", f"data:{half}", "data:z", ""])


def test_stm_2_the_size_of_an_event_is_counted_afresh_for_each_event() -> None:
    big = f"data:{'x' * MAX_EVENT_CHARS}"
    assert len(events([big, "", big, ""])) == 2


def test_stm_2_a_stream_of_exactly_the_limit_is_fine_and_one_more_character_is_not() -> None:
    piece = "z" * (MAX_EVENT_CHARS - len("data:"))
    count, rest = divmod(MAX_STREAM_CHARS, len(piece) + len("data:"))
    lines = [line for _ in range(count) for line in (f"data:{piece}", "")]
    filler = rest - len("data:")
    if filler >= 0:
        lines += [f"data:{'f' * filler}", ""]
    assert sum(len(line) for line in lines) <= MAX_STREAM_CHARS
    exact = MAX_STREAM_CHARS - sum(len(line) for line in lines)
    lines.append(":" + "c" * (exact - 1) if exact > 0 else "")
    assert sum(len(line) for line in lines) == MAX_STREAM_CHARS
    assert events(lines)
    with pytest.raises(ModelError):
        events([*lines, ":"])


def test_stm_2_a_last_event_of_several_lines_without_the_blank_line_is_joined_too() -> None:
    assert events(["data: a", "data: b"]) == ["a\nb"]


def test_stm_3_a_status_of_300_is_an_error_and_a_200_or_299_is_not() -> None:
    with pytest.raises(ModelError) as caught:
        stream(StreamingTransport(["moved"], status=300))
    assert caught.value.kind == "http"
    assert stream(StreamingTransport(sse("ok"), status=299)) == ["ok"]


def test_stm_3_an_error_body_is_read_only_up_to_a_limit_and_still_raises() -> None:
    lines = ["e" * 100] * 2000
    transport = StreamingTransport(lines, status=500)
    with pytest.raises(ModelError) as caught:
        stream(transport)
    assert caught.value.kind == "http"
    assert transport.delivered < 1000
