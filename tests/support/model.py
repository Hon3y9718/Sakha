"""A scripted model for tests of the agent loop."""

import asyncio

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


class ScriptedModel:
    """A `ModelProvider` that returns its scripted replies in order and records each request."""

    def __init__(self, *replies: ModelResponse | ModelError, delay: float = 0.0) -> None:
        self._replies = list(replies)
        self._delay = delay
        self.requests: list[ModelRequest] = []

    @property
    def spec(self) -> ModelSpec:
        return ModelSpec(Provider.OLLAMA, "scripted")

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        self.requests.append(request)
        await asyncio.sleep(self._delay)
        if not self._replies:
            raise AssertionError("the scripted model has no reply left")
        reply = self._replies.pop(0)
        if isinstance(reply, ModelError):
            raise reply
        return reply
