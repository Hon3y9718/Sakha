"""Acceptance tests for the provider check and recorder (docs/PLAN.md, REC 1-6). No network."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import Provider
from agentos.models.http import HttpResponse, HttpStream
from scripts.record_fixtures import PLANS, Plan, main, record
from tests.support.keychain import FakeKeychain
from tests.support.replies import text_reply, tool_call_reply
from tests.support.streams import Call, openai_stream

KEY = "tok-recorder-0123456789abcdef"
TOGETHER = Plan(Provider.TOGETHER, ("good-a", "cheap-b"), ("big-a", "big-b"))
PLAN = Plan(Provider.TOGETHER, ("cheap-a", "cheap-b"), ("big-a", "big-b"))


class FakeProvider:
    """An OpenAI-style server: `broken` models answer 404, `behaviour` changes what is said."""

    def __init__(
        self,
        *,
        broken: tuple[str, ...] = (),
        behaviour: Mapping[str, str] | None = None,
        echo_key: bool = False,
        usage_when_streaming: bool = True,
    ) -> None:
        self.broken = broken
        self.behaviour = dict(behaviour or {})
        self.echo_key = echo_key
        self.usage_when_streaming = usage_when_streaming
        self.models_called: list[str] = []
        self.headers_seen: list[Mapping[str, str]] = []

    def _answer(self, model: str, tools: bool) -> tuple[str, list[Call]]:
        mode = self.behaviour.get(model, "good")
        text = "Hello!" + (f" key={KEY}" if self.echo_key else "")
        if tools:
            tool = "read_file" if mode != "wrong tool" else "delete_file"
            return "", [("call_1", tool, ['{"path": "a.txt"}'])]
        return ("I have nothing to say." if mode == "silent" else text), []

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        model = str(body["model"])
        self.models_called.append(model)
        self.headers_seen.append(headers)
        if model in self.broken:
            return HttpResponse(404, "{}")
        text, calls = self._answer(model, "tools" in body)
        if calls:
            return HttpResponse(200, tool_call_reply(calls[0][1], path="a.txt"))
        return HttpResponse(200, text_reply(text))

    @asynccontextmanager
    async def stream_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> AsyncGenerator[HttpStream]:
        model = str(body["model"])
        self.models_called.append(model)
        self.headers_seen.append(headers)
        status = 404 if model in self.broken else 200
        text, calls = self._answer(model, "tools" in body)
        usage = (3, 4) if self.usage_when_streaming else None
        lines = openai_stream([text] if text else [], calls, usage=usage)

        async def deliver() -> AsyncIterator[str]:
            for line in lines if status == 200 else ["{}"]:
                yield line

        yield HttpStream(status, deliver())


def store(with_key: bool = True) -> LayeredSecretStore:
    environ = {"TOGETHER_API_KEY": KEY} if with_key else {}
    return LayeredSecretStore(
        environ=environ, dotenv=None, keychain=FakeKeychain(), warn=lambda _text: None
    )


def go(
    provider: FakeProvider,
    out: Path,
    *,
    plan: Plan = PLAN,
    tiers: tuple[str, ...] = ("cheap", "good"),
    with_key: bool = True,
) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = asyncio.run(
        record(
            providers=[Provider.TOGETHER],
            tiers=tiers,
            out_root=out,
            store=store(with_key),
            make_transport=lambda: provider,  # type: ignore[arg-type,return-value]
            say=lines.append,
            plans=(plan,),
        )
    )
    return code, lines


FILES = [
    "recorded_text.json",
    "recorded_tool_calls.json",
    "recorded_stream_text.sse",
    "recorded_stream_tool_calls.sse",
]


# REC 1 and 3


def test_rec_1_a_working_model_makes_four_calls_and_its_raw_replies_are_saved(
    tmp_path: Path,
) -> None:
    provider = FakeProvider()
    code, lines = go(provider, tmp_path, tiers=("cheap",))
    assert code == 0
    assert provider.models_called == ["cheap-a"] * 4
    saved = sorted(path.name for path in (tmp_path / "together").iterdir())
    assert saved == sorted(FILES)
    assert "Hello!" in (tmp_path / "together" / "recorded_text.json").read_text()
    assert "read_file" in (tmp_path / "together" / "recorded_tool_calls.json").read_text()
    assert (tmp_path / "together" / "recorded_stream_text.sse").read_text().startswith("data: ")
    assert any("cheap-a" in line and "ok" in line for line in lines)


def test_rec_1_a_model_that_does_not_work_is_skipped_for_the_next_one(tmp_path: Path) -> None:
    provider = FakeProvider(broken=("cheap-a",))
    code, lines = go(provider, tmp_path, tiers=("cheap",))
    assert code == 0
    assert set(provider.models_called) == {"cheap-a", "cheap-b"}
    assert any("cheap-a" in line and "failed" in line for line in lines)
    assert any("cheap-b" in line and "ok" in line for line in lines)
    assert (tmp_path / "together" / "recorded_text.json").exists()


@pytest.mark.parametrize(("mode", "why"), [("silent", "hello"), ("wrong tool", "read_file")])
def test_rec_1_a_model_that_answers_the_wrong_thing_does_not_count_as_working(
    mode: str, why: str, tmp_path: Path
) -> None:
    provider = FakeProvider(behaviour={"cheap-a": mode})
    code, lines = go(provider, tmp_path, tiers=("cheap",))
    assert code == 0
    failed = [line for line in lines if "cheap-a" in line]
    assert failed
    assert "failed" in failed[0]
    assert why in failed[0]
    assert any("cheap-b" in line and "ok" in line for line in lines)


# REC 2


def test_rec_2_each_line_says_provider_tier_model_result_and_tokens(tmp_path: Path) -> None:
    code, lines = go(FakeProvider(), tmp_path, tiers=("cheap",))
    (line,) = [line for line in lines if "cheap-a" in line]
    assert code == 0
    for part in ("together", "cheap", "cheap-a", "ok", "tokens"):
        assert part in line


def test_rec_2_a_provider_that_reports_no_tokens_when_streaming_is_noted(tmp_path: Path) -> None:
    code, lines = go(FakeProvider(usage_when_streaming=False), tmp_path, tiers=("cheap",))
    assert code == 0
    assert any("no token counts" in line for line in lines)


# REC 3


def test_rec_3_the_good_tier_is_checked_and_reported_but_never_saved(tmp_path: Path) -> None:
    provider = FakeProvider()
    code, lines = go(provider, tmp_path, tiers=("good",))
    assert code == 0
    assert set(provider.models_called) == {"big-a"}
    assert any("big-a" in line and "ok" in line for line in lines)
    assert not (tmp_path / "together").exists()


def test_rec_3_both_tiers_save_only_the_cheap_ones(tmp_path: Path) -> None:
    provider = FakeProvider()
    code, _ = go(provider, tmp_path)
    assert code == 0
    assert set(provider.models_called) == {"cheap-a", "big-a"}
    assert sorted(path.name for path in (tmp_path / "together").iterdir()) == sorted(FILES)


# REC 4


def test_rec_4_a_reply_that_contains_the_key_is_not_saved_and_the_key_is_never_printed(
    tmp_path: Path,
) -> None:
    code, lines = go(FakeProvider(echo_key=True), tmp_path, tiers=("cheap",))
    assert code == 1
    assert not (tmp_path / "together").exists() or not list((tmp_path / "together").iterdir())
    assert any("contains the key" in line for line in lines)
    assert KEY not in "\n".join(lines)


def test_rec_4_nothing_saved_holds_the_key_or_a_request_header(tmp_path: Path) -> None:
    provider = FakeProvider()
    go(provider, tmp_path)
    assert provider.headers_seen  # the key really was sent
    for path in (tmp_path / "together").iterdir():
        text = path.read_text()
        assert KEY not in text
        assert "Authorization" not in text
        assert "Bearer" not in text


# REC 5 and 6


def test_rec_5_when_no_model_of_a_tier_works_the_exit_code_is_one(tmp_path: Path) -> None:
    code, lines = go(FakeProvider(broken=("cheap-a", "cheap-b")), tmp_path, tiers=("cheap",))
    assert code == 1
    assert any("no working model" in line for line in lines)


def test_rec_5_an_unknown_provider_or_tier_is_a_usage_error(tmp_path: Path) -> None:
    assert main(["--provider", "bogus"]) == 2
    assert main(["--tier", "bogus"]) == 2


def test_rec_6_a_missing_key_is_reported_and_counts_as_a_failure(tmp_path: Path) -> None:
    provider = FakeProvider()
    code, lines = go(provider, tmp_path, with_key=False)
    assert code == 1
    assert any("no key" in line and "together" in line for line in lines)
    assert provider.models_called == []


# the table itself


def test_rec_1_the_plans_name_the_models_the_user_saw_first_and_a_stronger_tier() -> None:
    by_provider = {plan.provider: plan for plan in PLANS}
    assert set(by_provider) == {Provider.GEMINI, Provider.TOGETHER, Provider.OPENAI}
    assert by_provider[Provider.GEMINI].cheap[0] == "gemini-2.5-flash"
    assert by_provider[Provider.TOGETHER].cheap[0] == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert by_provider[Provider.OPENAI].cheap[0] == "gpt-4.1-mini"
    for plan in PLANS:
        assert len(plan.cheap) >= 2
        assert len(plan.good) >= 2
        assert not set(plan.cheap) & set(plan.good)
