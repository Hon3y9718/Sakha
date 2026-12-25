"""Reading and writing MCP messages: JSON-RPC 2.0 lines and bodies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TypeGuard, cast

from agentos.core.jsonvalue import JsonObject, JsonValue

REQUESTED_REVISION = "2025-11-25"
ACCEPTED_REVISIONS = frozenset({"2025-11-25", "2025-06-18"})
MAX_MESSAGE_BYTES = 1024 * 1024

PARSE_ERROR = -32700
INVALID_REQUEST = -32600

type MessageId = int | str
type Params = JsonObject | list[JsonValue] | None


class McpWriteError(Exception):
    """A message could not be written: it is over the size limit or not valid JSON."""


@dataclass(frozen=True, slots=True)
class Request:
    id: MessageId
    method: str
    params: Params = None


@dataclass(frozen=True, slots=True)
class Notification:
    method: str
    params: Params = None


@dataclass(frozen=True, slots=True)
class Result:
    id: MessageId
    result: JsonValue


@dataclass(frozen=True, slots=True)
class Failure:
    """An error response. `id` is None only when writing a reply to a message that had none."""

    id: MessageId | None
    code: int
    message: str
    data: JsonValue = None


@dataclass(frozen=True, slots=True)
class ProtocolError:
    """Input that is not a message; the text is fixed and `id` lets the sender be answered."""

    code: int
    message: str
    id: MessageId | None = None


type Message = Request | Notification | Result | Failure


def _is_id(value: JsonValue) -> TypeGuard[MessageId]:
    return isinstance(value, int | str) and not isinstance(value, bool)


def _reject_constant(_: str) -> None:
    raise ValueError


def _invalid(message: str, id_: JsonValue = None) -> ProtocolError:
    return ProtocolError(INVALID_REQUEST, message, id_ if _is_id(id_) else None)


def _read_failure(id_: MessageId, error: JsonValue) -> Failure | ProtocolError:
    if not isinstance(error, dict):
        return _invalid("error is not an object", id_)
    code, text = error.get("code"), error.get("message")
    if not isinstance(code, int) or isinstance(code, bool) or not isinstance(text, str):
        return _invalid("error needs an integer code and a message", id_)
    return Failure(id_, code, text, error.get("data"))


def read_message(data: bytes) -> Message | ProtocolError:
    """One stdio line (no newline) or HTTP body as a message; else a ProtocolError."""
    if len(data) > MAX_MESSAGE_BYTES:
        return ProtocolError(PARSE_ERROR, "message is over the size limit")
    try:
        loaded: JsonValue = json.loads(data.decode(), parse_constant=_reject_constant)
    except ValueError, RecursionError:
        return ProtocolError(PARSE_ERROR, "message is not valid JSON")
    if not isinstance(loaded, dict):
        return _invalid("message is not an object")
    value = cast(JsonObject, loaded)
    id_ = value.get("id")
    if value.get("jsonrpc") != "2.0":
        return _invalid("jsonrpc is not 2.0", id_)
    raw = value.get("params")
    params: Params = None
    if isinstance(raw, dict | list):
        params = raw
    elif "params" in value:
        return _invalid("params is not an object or array", id_)
    if "method" in value:
        method = value["method"]
        if not isinstance(method, str) or "result" in value or "error" in value:
            return _invalid("not a request or notification", id_)
        if "id" not in value:
            return Notification(method, params)
        if not _is_id(id_):
            return _invalid("id is not a string or integer")
        return Request(id_, method, params)
    if not _is_id(id_):
        return _invalid("id is not a string or integer")
    if ("result" in value) == ("error" in value):
        return _invalid("needs exactly one of result and error", id_)
    if "result" in value:
        return Result(id_, value["result"])
    return _read_failure(id_, value["error"])


def write_message(message: Message) -> bytes:
    """The message as one compact UTF-8 line with no newline; refuses one over the limit."""
    body: JsonObject = {"jsonrpc": "2.0"}
    match message:
        case Request(id_, method, params):
            body |= {"id": id_, "method": method}
            if params is not None:
                body["params"] = params
        case Notification(method, params):
            body["method"] = method
            if params is not None:
                body["params"] = params
        case Result(id_, result):
            body |= {"id": id_, "result": result}
        case Failure(id_, code, text, data):
            error: JsonObject = {"code": code, "message": text}
            if data is not None:
                error["data"] = data
            body |= {"id": id_, "error": error}
    try:
        line = json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
    except ValueError as exc:
        raise McpWriteError("message cannot be written as JSON") from exc
    if len(line) > MAX_MESSAGE_BYTES:
        raise McpWriteError("message is over the size limit")
    return line
