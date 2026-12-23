"""Hand-built server-sent streams in each provider's format, for tests."""

import json
from collections.abc import Sequence

from tests.support.transport import sse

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
