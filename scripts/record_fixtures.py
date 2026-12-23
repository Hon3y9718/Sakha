"""Records real provider replies as test fixtures and checks the adapters against them.

It makes real calls, so it is run by hand: `uv run python scripts/record_fixtures.py`. Keys come
from the secret store (environment, a development `.env` in this folder, the keychain) and are
never printed or saved.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import keyring

from agentos.cli.runtime import make_model
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.config import default_secret_name
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import (
    ModelError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    Provider,
    TextPart,
    ToolCall,
    ToolSpec,
    UserMessage,
)
from agentos.core.secrets import Secret, SecretError, SecretStore
from agentos.models.http import HttpResponse, HttpStream, HttpTransport, HttpxTransport

CALL_SECONDS = 120.0
TIERS = ("cheap", "good")


@dataclass(frozen=True, slots=True)
class Plan:
    """The models to try for one provider: a cheap tier and a stronger one, best choice first."""

    provider: Provider
    cheap: tuple[str, ...]
    good: tuple[str, ...]


PLANS: tuple[Plan, ...] = (
    Plan(
        Provider.GEMINI,
        ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3.5-flash"),
        ("gemini-2.5-pro", "gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.7-flash"),
    ),
    Plan(
        Provider.TOGETHER,
        # Found by trying each listed model: many listed ones are not served to this account.
        (
            "deepseek-ai/DeepSeek-V4.1-Flash",
            "MiniMaxAI/MiniMax-M3.1-Flash",
            "zai-org/GLM-5.3-Flash",
        ),
        (
            "moonshotai/Kimi-K3.1-Pro",
            "zai-org/GLM-5.3",
            "meta-models/Muse-Spark-Open-816B-A42B",
        ),
    ),
    Plan(
        Provider.OPENAI,
        ("gpt-4.1-mini", "gpt-4o-mini", "gpt-5.4-mini"),
        ("gpt-4.1", "gpt-4o", "gpt-5.4"),
    ),
)

TEXT_REQUEST = ModelRequest(
    "You are being tested. Answer in as few words as you can.",
    (UserMessage("Say exactly: Hello!"),),
    (),
)
TOOL_REQUEST = ModelRequest(
    "Use the tools to do what is asked. Do not answer in words.",
    (UserMessage("Read the file a.txt"),),
    (
        ToolSpec(
            "read_file",
            "Reads a file",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ),
)
FILE_NAMES = (
    "recorded_text.json",
    "recorded_stream_text.sse",
    "recorded_tool_calls.json",
    "recorded_stream_tool_calls.sse",
)


class _Tee:
    """An `HttpTransport` that passes everything through and keeps the replies that came back."""

    def __init__(self, inner: HttpTransport) -> None:
        self._inner = inner
        self.bodies: list[str] = []

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        reply = await self._inner.post_json(url, headers, body)
        if reply.status == 200:
            self.bodies.append(reply.body)
        return reply

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        seen: list[str] = []
        async with self._inner.stream_json(url, headers, body) as stream:

            async def copy() -> AsyncGenerator[str]:
                async for line in stream.lines:
                    seen.append(line)
                    yield line

            try:
                yield HttpStream(stream.status, copy())
            finally:  # the adapter may stop reading at the end marker; keep what it read
                if stream.status == 200:
                    self.bodies.append("\n".join(seen) + "\n")


@dataclass(slots=True)
class _Outcome:
    why: str | None = None  # None means the model works
    tokens: tuple[int, int] = (0, 0)
    streaming_counts_tokens: bool = True
    files: dict[str, str] = field(default_factory=dict[str, str])


def _text(response: ModelResponse) -> str:
    return "".join(part.text for part in response.parts if isinstance(part, TextPart))


def _read_file_call(response: ModelResponse) -> bool:
    return any(
        isinstance(part, ToolCall) and part.name == "read_file" and "a.txt" in str(part.args)
        for part in response.parts
    )


async def _check(provider: Provider, name: str, key: Secret, inner: HttpTransport) -> _Outcome:
    """Makes the four calls through the real adapter and says what, if anything, went wrong."""
    tee = _Tee(inner)
    model = make_model(ModelSpec(provider, name), tee, key)
    outcome = _Outcome()
    pieces: list[str] = []
    steps = (
        ("plain question", TEXT_REQUEST, False),
        ("plain question, streamed", TEXT_REQUEST, True),
        ("tool question", TOOL_REQUEST, False),
        ("tool question, streamed", TOOL_REQUEST, True),
    )
    for label, request, streamed in steps:
        pieces.clear()
        try:
            async with asyncio.timeout(CALL_SECONDS):
                response = await model.complete(request, pieces.append if streamed else None)
        except ModelError as error:
            outcome.why = f"{error.kind} on the {label} ({error})"
            return outcome
        except TimeoutError:
            outcome.why = f"timed out on the {label}"
            return outcome
        if request is TEXT_REQUEST:
            if "hello" not in _text(response).lower():
                outcome.why = f"the answer to the {label} did not say hello"
            elif streamed and "".join(pieces) != _text(response):
                outcome.why = "the streamed pieces did not add up to the streamed answer"
        elif not _read_file_call(response):
            outcome.why = f"the {label} did not call read_file with a.txt"
        if outcome.why is not None:
            return outcome
        if not streamed:
            outcome.tokens = (response.usage.input_tokens, response.usage.output_tokens)
        elif response.usage.input_tokens + response.usage.output_tokens == 0:
            outcome.streaming_counts_tokens = False
    if len(tee.bodies) != len(FILE_NAMES):
        outcome.why = "the replies could not all be recorded"
        return outcome
    outcome.files = dict(zip(FILE_NAMES, tee.bodies, strict=True))
    if any(key.reveal() in content for content in outcome.files.values()):
        outcome.files = {}
        outcome.why = "a reply contains the key, so nothing was saved"
    return outcome


async def record(
    *,
    providers: Sequence[Provider],
    tiers: Sequence[str],
    out_root: Path,
    store: SecretStore,
    make_transport: Callable[[], HttpTransport],
    say: Callable[[str], None],
    plans: Sequence[Plan] = PLANS,
) -> int:
    """Checks each provider and tier; returns 0 if all worked, else 1."""
    failures = 0
    for plan in plans:
        if plan.provider not in providers:
            continue
        label = plan.provider.value
        name = default_secret_name(plan.provider)
        try:
            key = store.get(name)
        except SecretError:
            say(f"{label}: no key found (looked for {name})")
            failures += 1
            continue
        for tier in tiers:
            for model in plan.cheap if tier == "cheap" else plan.good:
                outcome = await _check(plan.provider, model, key, make_transport())
                if outcome.why is not None:
                    say(f"{label} {tier} {model}: failed - {outcome.why}")
                    continue
                tin, tout = outcome.tokens
                say(f"{label} {tier} {model}: ok ({tin} tokens in, {tout} out)")
                if not outcome.streaming_counts_tokens:
                    say(f"  note: {label} gives no token counts when streaming")
                if tier == "cheap":
                    folder = out_root / label
                    folder.mkdir(parents=True, exist_ok=True)
                    for file_name, content in outcome.files.items():
                        (folder / file_name).write_text(content)
                    say(f"  saved {len(outcome.files)} recorded replies in {folder}")
                break
            else:
                say(f"{label} {tier}: no working model")
                failures += 1
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point: `uv run python scripts/record_fixtures.py [--provider P] [--tier T]`."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider", action="append", choices=[plan.provider.value for plan in PLANS]
    )
    parser.add_argument("--tier", choices=[*TIERS, "both"], default="both")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    providers = [Provider(name) for name in args.provider or [p.provider.value for p in PLANS]]
    store = LayeredSecretStore(
        environ=os.environ,
        dotenv=Path(".env"),
        keychain=keyring,
        warn=lambda text: print(text, file=sys.stderr),
    )
    return asyncio.run(
        record(
            providers=providers,
            tiers=TIERS if args.tier == "both" else (args.tier,),
            out_root=Path(__file__).resolve().parents[1] / "tests" / "fixtures",
            store=store,
            make_transport=lambda: HttpxTransport(60.0),
            say=print,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
