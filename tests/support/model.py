"""A scripted model for tests of the agent loop."""

import asyncio
from dataclasses import dataclass

from agentos.core.models import (
    ModelError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Part,
    Provider,
    TextPart,
    TextSink,
    ToolCall,
    Usage,
)


def says(text: str) -> ModelResponse:
    """A model reply with only text."""
    return ModelResponse((TextPart(text),), Usage(10, 5))


def calls(*tool_calls: ToolCall, text: str = "") -> ModelResponse:
    """A model reply that asks for tool calls, optionally with some text."""
    parts: tuple[Part, ...] = (*([TextPart(text)] if text else []), *tool_calls)
    return ModelResponse(parts, Usage(20, 8))


@dataclass(frozen=True)
class Streamed:
    """A reply that is handed over in pieces first; it can then hang or fail like a real stream."""

    response: ModelResponse
    pieces: tuple[str, ...]
    hang: bool = False
    fail: ModelError | None = None


class ScriptedModel:
    """A `ModelProvider` that returns its scripted replies in order and records each request."""

    def __init__(self, *replies: ModelResponse | ModelError | Streamed, delay: float = 0.0) -> None:
        self._replies = list(replies)
        self.listened: list[bool] = []  # whether each call was given a listener for the text
        self._delay = delay
        self.requests: list[ModelRequest] = []

    @property
    def spec(self) -> ModelSpec:
        return ModelSpec(Provider.OLLAMA, "scripted")

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        self.requests.append(request)
        self.listened.append(on_text is not None)
        await asyncio.sleep(self._delay)
        if not self._replies:
            raise AssertionError("the scripted model has no reply left")
        reply = self._replies.pop(0)
        if isinstance(reply, ModelError):
            raise reply
        if isinstance(reply, Streamed):
            if on_text is not None:
                for piece in reply.pieces:
                    on_text(piece)
                    await asyncio.sleep(0)
            if reply.hang:
                await asyncio.Event().wait()
            if reply.fail is not None:
                raise reply.fail
            return reply.response
        return reply
