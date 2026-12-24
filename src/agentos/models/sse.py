"""Server-sent events: the way providers send a reply a piece at a time."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from typing import cast

from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ModelError, ToolCall
from agentos.models.http import HttpTransport, TransportError, check_status

MAX_EVENT_CHARS = 1024 * 1024
MAX_STREAM_CHARS = 8 * 1024 * 1024
MAX_ERROR_BODY_CHARS = 64 * 1024


def _too_big(what: str) -> ModelError:
    return ModelError("malformed", f"the provider's reply is too big ({what})")


async def sse_events(lines: AsyncIterator[str]) -> AsyncGenerator[str]:
    """The data of each event in a stream of lines."""
    data: list[str] = []
    event_chars = stream_chars = 0
    async for raw in lines:
        stream_chars += len(raw)
        if stream_chars > MAX_STREAM_CHARS:
            raise _too_big("the whole stream")
        line = raw.removesuffix("\r")
        if not line:
            if data:
                yield "\n".join(data)
                data, event_chars = [], 0
            continue
        field, _, value = line.partition(":")
        if field != "data":  # comments (no field name) and every other field are ignored
            continue
        data.append(value.removeprefix(" "))
        event_chars += len(value)
        if event_chars > MAX_EVENT_CHARS:
            raise _too_big("one event")
    if data:
        yield "\n".join(data)


async def stream_sse(
    transport: HttpTransport, url: str, headers: Mapping[str, str], body: JsonObject
) -> AsyncGenerator[str]:
    """The data of each event of a streamed reply; raises `ModelError` as `send_json` does."""
    try:
        async with transport.stream_json(url, headers, body) as reply:
            if not 200 <= reply.status < 300:
                text: list[str] = []
                size = 0
                async for line in reply.lines:
                    text.append(line)
                    size += len(line)
                    if size > MAX_ERROR_BODY_CHARS:
                        break
                check_status(reply.status, "\n".join(text))
            async for event in sse_events(reply.lines):
                yield event
    except TransportError as error:
        raise ModelError("transport", str(error)) from None


def tool_call(call_id: str, name: str, text: str) -> ToolCall:
    """A tool call whose arguments came as text, maybe in pieces; empty text means none.

    Text that is not valid JSON marks the call bad (never repeated), so the agent can ask again.
    """
    try:
        arguments = json.loads(text or "{}")
    except ValueError:
        return ToolCall(call_id, name, {}, bad_arguments=True)
    if not isinstance(arguments, dict):
        raise ModelError("malformed", "a tool call's arguments were not a JSON object")
    return ToolCall(call_id, name, cast("JsonObject", arguments))
