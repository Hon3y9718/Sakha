"""MCP message reading and writing (PLAN.md, CONN 6)."""

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.mcp import (
    ACCEPTED_REVISIONS,
    INVALID_REQUEST,
    MAX_MESSAGE_BYTES,
    PARSE_ERROR,
    REQUESTED_REVISION,
    Failure,
    McpWriteError,
    Notification,
    ProtocolError,
    Request,
    Result,
    read_message,
    write_message,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mcp"

json_values: st.SearchStrategy[JsonValue] = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(), inner, max_size=4),
    max_leaves=12,
)
ids = st.integers() | st.text()
params: st.SearchStrategy[JsonObject | list[JsonValue] | None] = (
    st.none()
    | st.dictionaries(st.text(), json_values, max_size=3)
    | st.lists(json_values, max_size=3)
)

# Starts with a character no fixed error text contains, so it cannot match by chance.
secrets = st.text().map(lambda text: "\u03a9\u03a9" + text)


def _encode(value: object) -> bytes:
    return json.dumps(value).encode()


def _protocol_error(data: bytes) -> ProtocolError:
    message = read_message(data)
    assert isinstance(message, ProtocolError)
    return message


def test_conn_6_constants() -> None:
    assert REQUESTED_REVISION == "2025-11-25"
    assert frozenset({"2025-11-25", "2025-06-18"}) == ACCEPTED_REVISIONS
    assert MAX_MESSAGE_BYTES == 1024 * 1024
    assert (PARSE_ERROR, INVALID_REQUEST) == (-32700, -32600)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("initialize_request", Request),
        ("initialize_result", Result),
        ("initialized_notification", Notification),
        ("tools_list_result", Result),
        ("tools_call_text_result", Result),
        ("tools_call_structured_result", Result),
        ("tools_call_image_result", Result),
        ("tools_call_error_result", Result),
        ("error_response", Failure),
        ("tools_list_changed_notification", Notification),
        ("sampling_request", Request),
        ("elicitation_request", Request),
        ("elicitation_url_request", Request),
    ],
)
def test_conn_6_fixture_reads_as_its_kind(name: str, expected: type) -> None:
    line = (FIXTURES / f"{name}.json").read_bytes().rstrip(b"\n")
    assert type(read_message(line)) is expected


def test_conn_6_fixture_fields() -> None:
    elicit = read_message((FIXTURES / "elicitation_request.json").read_bytes().strip())
    assert isinstance(elicit, Request)
    assert (elicit.id, elicit.method) == ("elicit-1", "elicitation/create")
    assert isinstance(elicit.params, dict)
    url_elicit = read_message((FIXTURES / "elicitation_url_request.json").read_bytes().strip())
    assert isinstance(url_elicit, Request)
    assert isinstance(url_elicit.params, dict)
    assert url_elicit.params["mode"] == "url"
    failure = read_message((FIXTURES / "error_response.json").read_bytes().strip())
    assert failure == Failure(7, -32602, "Unknown tool: invalid_tool_name", None)


@given(st.binary(max_size=300))
def test_conn_6_any_bytes_give_message_or_protocol_error(data: bytes) -> None:
    assert isinstance(read_message(data), Request | Notification | Result | Failure | ProtocolError)


@given(json_values)
def test_conn_6_any_json_gives_message_or_protocol_error(value: JsonValue) -> None:
    message = read_message(_encode(value))
    assert isinstance(message, Request | Notification | Result | Failure | ProtocolError)


@given(ids, st.text(), params)
def test_conn_6_request_and_notification_round_trip(
    id_: int | str, method: str, p: JsonObject | list[JsonValue] | None
) -> None:
    request = Request(id_, method, p)
    notification = Notification(method, p)
    assert read_message(write_message(request)) == request
    assert read_message(write_message(notification)) == notification


@given(ids, json_values, st.integers(), st.text(), json_values)
def test_conn_6_responses_round_trip(
    id_: int | str, result: JsonValue, code: int, text: str, data: JsonValue
) -> None:
    assert read_message(write_message(Result(id_, result))) == Result(id_, result)
    failure = Failure(id_, code, text, data)
    assert read_message(write_message(failure)) == failure


@given(ids, json_values, st.text())
def test_conn_6_written_message_is_one_compact_line(
    id_: int | str, result: JsonValue, method: str
) -> None:
    for message in (Result(id_, result), Request(id_, method, None), Notification(method, None)):
        line = write_message(message)
        assert b"\n" not in line
        assert b"\r" not in line
    assert (
        write_message(Result(1, {"a": [1, 2]})) == b'{"jsonrpc":"2.0","id":1,"result":{"a":[1,2]}}'
    )


@pytest.mark.parametrize(
    "value",
    [
        [],
        [{"jsonrpc": "2.0", "id": 1, "method": "ping"}],
        "text",
        7,
        None,
        {},
        {"id": 1, "method": "ping"},
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
        {"jsonrpc": 2.0, "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": 5},
        {"jsonrpc": "2.0", "id": 1.5, "method": "ping"},
        {"jsonrpc": "2.0", "id": True, "method": "ping"},
        {"jsonrpc": "2.0", "id": None, "method": "ping"},
        {"jsonrpc": "2.0", "id": [1], "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": 3},
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": None},
        {"jsonrpc": "2.0", "method": "ping", "params": "x"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "result": 1},
        {"jsonrpc": "2.0", "method": "ping", "error": {"code": 1, "message": "m"}},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "result": 1, "error": {"code": 1, "message": "m"}},
        {"jsonrpc": "2.0", "result": 1},
        {"jsonrpc": "2.0", "id": None, "result": 1},
        {"jsonrpc": "2.0", "id": True, "result": 1},
        {"jsonrpc": "2.0", "id": 1, "error": "bad"},
        {"jsonrpc": "2.0", "id": 1, "error": {"message": "m"}},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": "1", "message": "m"}},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": True, "message": "m"}},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": 1.5, "message": "m"}},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": 1}},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": 5}},
    ],
)
def test_conn_6_wrong_shape_is_invalid_request(value: object) -> None:
    assert _protocol_error(_encode(value)).code == INVALID_REQUEST


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"{",
        b"\xff\xfe{}",
        b'{"jsonrpc":"2.0","id":NaN,"method":"p"}',
        b"[" * 100000,
    ],
)
def test_conn_6_unreadable_input_is_parse_error(data: bytes) -> None:
    assert _protocol_error(data).code == PARSE_ERROR


def test_conn_6_huge_number_is_an_error_not_a_crash() -> None:
    assert isinstance(
        read_message(b'{"jsonrpc":"2.0","id":1,"result":' + b"9" * 20000 + b"}"), ProtocolError
    )


def _padded(size: int) -> bytes:
    base = b'{"jsonrpc":"2.0","method":"m","params":{"p":""}}'
    return base[:-3] + b"a" * (size - len(base)) + base[-3:]


def test_conn_6_message_of_exactly_one_mebibyte_is_read() -> None:
    data = _padded(MAX_MESSAGE_BYTES)
    assert len(data) == MAX_MESSAGE_BYTES
    assert isinstance(read_message(data), Notification)


def test_conn_6_message_over_one_mebibyte_is_parse_error() -> None:
    data = _padded(MAX_MESSAGE_BYTES + 1)
    assert _protocol_error(data).code == PARSE_ERROR


def test_conn_6_size_is_checked_before_decoding() -> None:
    assert _protocol_error(b"\xff" * (MAX_MESSAGE_BYTES + 1)).code == PARSE_ERROR


def test_conn_6_writer_refuses_message_over_the_limit() -> None:
    with pytest.raises(McpWriteError):
        write_message(Result(1, "a" * MAX_MESSAGE_BYTES))


def test_conn_6_writer_accepts_message_at_the_limit() -> None:
    overhead = len(write_message(Result(1, "")))
    assert len(write_message(Result(1, "a" * (MAX_MESSAGE_BYTES - overhead)))) == MAX_MESSAGE_BYTES


def test_conn_6_writer_refuses_values_json_cannot_carry() -> None:
    with pytest.raises(McpWriteError):
        write_message(Result(1, float("nan")))


@given(
    secrets,
    st.sampled_from(["method", "result", "error", "params", "jsonrpc", "extra"]),
)
def test_conn_6_error_text_never_repeats_input(secret: str, field: str) -> None:
    message = {"jsonrpc": "2.0", "id": 1, "method": "m", "result": 1, "error": 2, field: secret}
    error = _protocol_error(_encode(message))
    assert secret not in error.message
    assert all(ord(c) >= 32 and ord(c) != 127 for c in error.message)


@given(secrets)
def test_conn_6_parse_error_text_never_repeats_input(secret: str) -> None:
    error = _protocol_error(b"{" + secret.encode() + b"\xff")
    assert secret not in error.message
    assert all(ord(c) >= 32 and ord(c) != 127 for c in error.message)


def test_conn_6_invalid_request_keeps_a_valid_id_so_it_can_be_answered() -> None:
    assert _protocol_error(_encode({"jsonrpc": "1.0", "id": "abc", "method": "m"})).id == "abc"
    assert _protocol_error(_encode({"jsonrpc": "2.0", "id": 1.5, "method": "m"})).id is None


@pytest.mark.parametrize(
    "value",
    [
        {"jsonrpc": "2.0", "id": 4, "method": "m", "params": 3},
        {"jsonrpc": "2.0", "id": 4, "method": 5},
        {"jsonrpc": "2.0", "id": 4},
        {"jsonrpc": "2.0", "id": 4, "result": 1, "error": {"code": 1, "message": "m"}},
        {"jsonrpc": "2.0", "id": 4, "error": "bad"},
        {"jsonrpc": "2.0", "id": 4, "error": {"code": 1}},
    ],
)
def test_conn_6_every_invalid_response_or_request_keeps_its_id(value: object) -> None:
    assert _protocol_error(_encode(value)).id == 4


@pytest.mark.parametrize("bad_id", [1.5, True, [1], {"a": 1}])
def test_conn_6_an_id_that_is_not_a_string_or_integer_is_never_kept(bad_id: object) -> None:
    for value in (
        {"jsonrpc": "1.0", "id": bad_id, "method": "m"},
        {"jsonrpc": "2.0", "id": bad_id, "method": "m"},
        {"jsonrpc": "2.0", "id": bad_id, "result": 1},
    ):
        assert _protocol_error(_encode(value)).id is None
