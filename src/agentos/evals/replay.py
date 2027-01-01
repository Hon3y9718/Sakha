"""Recorded model replies: the recorder that saves them and the model that replays them offline."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import (
    AssistantMessage,
    Message,
    ModelError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Part,
    TextPart,
    TextSink,
    ToolCall,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Redactor, Secret
from agentos.evals.cases import Category

# Provider key prefixes followed by at least 16 key characters, not glued to a longer word.
_KEY_SHAPE = re.compile(r"(?<![A-Za-z0-9])(?:sk-|gsk_|AIza)[A-Za-z0-9_-]{16,}")


class NotRecorded(Exception):
    """There is no recording for this case and model."""


class RecordingError(Exception):
    """A recording file that cannot be read. The message names the file."""


class HoldsSecret(Exception):
    """A recording that holds a key or something shaped like one. The message never shows it."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Text(_Strict):
    type: Literal["text"] = "text"
    text: str


class _Call(_Strict):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    args: JsonObject
    bad_arguments: bool


type _PartRecord = Annotated[_Text | _Call, Field(discriminator="type")]


class _Request(_Strict):
    system_sha256: str  # the prompt itself is never saved
    messages: list[JsonObject]
    tools: list[JsonObject]


class _Reply(_Strict):
    parts: list[_PartRecord]
    input_tokens: int
    output_tokens: int
    cut_off_at: int | None
    latency_ms: int


class _Exchange(_Strict):
    request: _Request
    reply: _Reply


class Recording(_Strict):
    """The saved replies of one case for one model, in order."""

    exchanges: list[_Exchange]


def recording_path(root: Path, category: Category, name: str, spec: ModelSpec) -> Path:
    """Where the recording of this case for this model lives, always inside the case folder."""
    model = spec.model.replace("/", "_").replace(":", "_").replace("\\", "_")
    return root / category.value / name / f"{spec.provider.value}-{model}.json"


def load_recording(path: Path) -> Recording:
    """Reads a recording; `NotRecorded` if there is none, `RecordingError` if it is bad."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NotRecorded(str(path)) from None
    except (OSError, UnicodeDecodeError) as error:
        raise RecordingError(f"cannot read recording {path}: {error}") from None
    try:
        return Recording.model_validate_json(text)
    except ValidationError as error:
        raise RecordingError(
            f"recording {path} is malformed: {error.error_count()} errors"
        ) from None


def _strings(value: JsonValue) -> Iterator[str]:
    """Every string in a JSON structure, dict keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)


CASE_ROOT = "{case}"  # stands for the case's throwaway folder in a saved recording
HOME_ROOT = "{home}"  # stands for the case's throwaway home folder


def _swap(value: JsonValue, old: str, new: str) -> JsonValue:
    """The same JSON with `old` replaced by `new` in every string, dict keys included."""
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_swap(item, old, new) for item in value]
    if isinstance(value, dict):
        return _swap_object(value, old, new)
    return value


def _swap_object(value: JsonObject, old: str, new: str) -> JsonObject:
    return {key.replace(old, new): _swap(item, old, new) for key, item in value.items()}


def _in_root(value: JsonObject, root: str | None, new: str) -> JsonObject:
    return value if root is None else _swap_object(value, root, new)


def _masked(value: JsonObject, root: str | None, home: str | None) -> JsonObject:
    """The JSON with the case's folders replaced by their placeholders."""
    return _in_root(_in_root(value, root, CASE_ROOT), home, HOME_ROOT)


def _record_part(part: Part) -> _PartRecord:
    if isinstance(part, TextPart):
        return _Text(text=part.text)
    return _Call(id=part.id, name=part.name, args=part.args, bad_arguments=part.bad_arguments)


def _part(record: _PartRecord) -> Part:
    if isinstance(record, _Text):
        return TextPart(record.text)
    return ToolCall(record.id, record.name, record.args, record.bad_arguments)


def _in_case(part: Part, root: str | None, home: str | None) -> Part:
    """A recorded part with the folder placeholders replaced by the current folders."""
    pairs = [(CASE_ROOT, root), (HOME_ROOT, home)]
    if isinstance(part, TextPart):
        text = part.text
        for placeholder, folder in pairs:
            text = text if folder is None else text.replace(placeholder, folder)
        return TextPart(text)
    args = part.args
    for placeholder, folder in pairs:
        args = args if folder is None else _swap_object(args, placeholder, folder)
    return ToolCall(part.id, part.name, args, part.bad_arguments)


def _message(message: Message) -> JsonObject:
    match message:
        case UserMessage(text):
            return {"role": "user", "text": text}
        case AssistantMessage(parts):
            return {
                "role": "assistant",
                "parts": [_record_part(p).model_dump(mode="json") for p in parts],
            }
        case ToolResultsMessage(results):
            return {
                "role": "tool_results",
                "results": [
                    {"call_id": r.call_id, "content": r.content, "is_error": r.is_error}
                    for r in results
                ],
            }


def _tool(tool: ToolSpec) -> JsonObject:
    return {
        "name": tool.name,
        "description": tool.description,
        "input_schema": tool.input_schema,
    }


def _request(request: ModelRequest) -> _Request:
    return _Request(
        system_sha256=hashlib.sha256(request.system.encode()).hexdigest(),
        messages=[_message(m) for m in request.messages],
        tools=[_tool(t) for t in request.tools],
    )


class ReplayModel:
    """Gives a recording's replies back in order, with no network.

    If the agent sends a conversation or tool list the recording does not match, or asks for more
    replies than were recorded, `stale` says why and the call fails so the task ends. A changed
    system prompt alone only adds a line to `warnings`.
    """

    def __init__(
        self,
        recording: Recording,
        spec: ModelSpec,
        root: str | None = None,
        home: str | None = None,
    ) -> None:
        self._exchanges = recording.exchanges
        self._spec = spec
        self._root = root
        self._home = home
        self._turn = 0
        self.stale: str | None = None
        self.warnings: list[str] = []

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        turn = self._turn + 1
        if self._turn >= len(self._exchanges):
            self._fail(f"turn {turn}: asked for more replies than the {self._turn} recorded")
        recorded = self._exchanges[self._turn]
        sent = _request(request)
        masked = [_masked(m, self._root, self._home) for m in sent.messages]
        if masked != recorded.request.messages:
            self._fail(f"turn {turn}: the conversation differs from the recording")
        if sent.tools != recorded.request.tools:
            self._fail(f"turn {turn}: the tool list differs from the recording")
        if sent.system_sha256 != recorded.request.system_sha256:
            self.warnings.append(f"turn {turn}: the system prompt differs from the recording")
        self._turn += 1
        reply = recorded.reply
        parts = tuple(_in_case(_part(p), self._root, self._home) for p in reply.parts)
        if on_text is not None:
            for part in parts:
                if isinstance(part, TextPart):
                    on_text(part.text)
        return ModelResponse(
            parts, Usage(reply.input_tokens, reply.output_tokens), reply.cut_off_at
        )

    def _fail(self, reason: str) -> None:
        self.stale = reason
        raise ModelError("malformed", f"stale recording: {reason}")


class RecordingModel:
    """Wraps a real model, passes every call through and keeps the exchanges to save."""

    def __init__(
        self,
        inner: ModelProvider,
        clock: Callable[[], float] = time.monotonic,
        root: str | None = None,
        home: str | None = None,
    ) -> None:
        self._inner = inner
        self._root = root
        self._home = home
        self._clock = clock
        self._exchanges: list[_Exchange] = []

    @property
    def spec(self) -> ModelSpec:
        return self._inner.spec

    async def complete(
        self, request: ModelRequest, on_text: TextSink | None = None
    ) -> ModelResponse:
        started = self._clock()
        response = await self._inner.complete(request, on_text)
        latency_ms = round((self._clock() - started) * 1000)
        reply = _Reply(
            parts=[_record_part(p) for p in response.parts],
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cut_off_at=response.cut_off_at,
            latency_ms=latency_ms,
        )
        self._exchanges.append(_Exchange(request=_request(request), reply=reply))
        return response

    def save(self, path: Path, secrets: Iterable[Secret]) -> None:
        """Writes the recording; raises `HoldsSecret`, writing nothing, if it holds a secret."""
        data = _masked(
            Recording(exchanges=self._exchanges).model_dump(mode="json"), self._root, self._home
        )
        recording = Recording.model_validate(data)
        if Redactor(secrets).redact_json(data) != data or any(
            _KEY_SHAPE.search(s) for s in _strings(data)
        ):
            raise HoldsSecret("the recording holds a secret or something shaped like a key")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(recording.model_dump_json(indent=2) + "\n", encoding="utf-8")
