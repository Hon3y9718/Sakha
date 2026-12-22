"""Scripted model replies in the OpenAI chat format, and a transport that plays them in order."""

import asyncio
import json
from collections.abc import Mapping

from agentos.core.jsonvalue import JsonObject
from agentos.models.http import HttpResponse
from tests.support.transport import FixtureTransport, Sent


def text_reply(text: str) -> str:
    """A reply that just says `text`."""
    message = {"role": "assistant", "content": text}
    return json.dumps(
        {
            "choices": [{"message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }
    )


def tool_call_reply(name: str, **args: str) -> str:
    """A reply that asks for one tool call."""
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return json.dumps(
        {
            "choices": [{"message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }
    )


class InOrder(FixtureTransport):
    """Replies in order; the last reply repeats."""

    def __init__(self, *replies: str) -> None:
        super().__init__()
        self._replies = list(replies)

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        self.sent.append(Sent(url, dict(headers), body))
        return HttpResponse(
            200, self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        )


class Held(FixtureTransport):
    """Answers only after `release` is set, so a task can be left running while a test looks."""

    def __init__(self, reply: str) -> None:
        super().__init__(reply=reply)
        self.release = asyncio.Event()

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        await self.release.wait()
        return await super().post_json(url, headers, body)


class FailsOnce(FixtureTransport):
    """Breaks with an unexpected error on the first call, then answers."""

    def __init__(self, reply: str) -> None:
        super().__init__(reply=reply)
        self._failed = False

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        if not self._failed:
            self._failed = True
            raise RuntimeError("boom")
        return await super().post_json(url, headers, body)
