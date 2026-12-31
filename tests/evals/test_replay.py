"""Acceptance tests for offline replay and the recorder (docs/PLAN.md, EVAL 4, 5 and 11)."""

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import (
    AssistantMessage,
    ModelError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    TextPart,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Channel, Failed, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import ToolRegistry
from agentos.evals.cases import Category
from agentos.evals.replay import (
    HoldsSecret,
    NotRecorded,
    RecordingError,
    RecordingModel,
    ReplayModel,
    load_recording,
    recording_path,
)
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.tools import FakeTool

SPEC = ModelSpec.parse("together:deepseek-ai/DeepSeek-V4.1-Flash")
ECHO = ToolSpec("echo", "echoes", {"type": "object"})
FIRST = ModelRequest("be helpful", (UserMessage("hi"),), (ECHO,))
CALL = ToolCall("c1", "echo", {"n": 1})


def ticks(*seconds: float) -> Callable[[], float]:
    values = iter(seconds)
    return lambda: next(values)


def run_agent(model: ModelProvider, tool: str = "echo", prompt: str = "p") -> TaskStatus:
    registry = ToolRegistry()
    registry.register(FakeTool(tool))
    clock = FixedClock(Timestamp(1_766_000_000_000))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "hi", clock)
    ctx = AgentContext(ScriptedApprover(), ListAuditLog(), clock, Redactor([]))
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10, system_prompt=prompt)
    return asyncio.run(agent.run(task, (), ctx))


def record_run(tmp_path: Path, *replies: ModelResponse) -> Path:
    """A 'live' run of the agent against a scripted model, saved as a recording."""
    recorder = RecordingModel(ScriptedModel(*replies), clock=lambda: 0.0)
    run_agent(recorder)
    path = tmp_path / "rec.json"
    recorder.save(path, ())
    return path


def record_requests(tmp_path: Path, *exchanges: tuple[ModelRequest, ModelResponse]) -> Path:
    recorder = RecordingModel(ScriptedModel(*(r for _, r in exchanges)), clock=lambda: 0.0)
    for request, _ in exchanges:
        asyncio.run(recorder.complete(request))
    path = tmp_path / "rec.json"
    recorder.save(path, ())
    return path


def replay_of(path: Path) -> ReplayModel:
    return ReplayModel(load_recording(path), SPEC)


# EVAL 4


def test_eval_4_recording_path_stays_inside_the_case_folder():
    path = recording_path(Path("fx"), Category.TOOLS, "read-file", SPEC)
    assert path == Path("fx/tools/read-file/together-deepseek-ai_DeepSeek-V4.1-Flash.json")
    odd = recording_path(Path("fx"), Category.TASK, "x", ModelSpec.parse("ollama:llama3:8b"))
    assert odd == Path("fx/task/x/ollama-llama3_8b.json")


def test_eval_4_a_recorded_run_replays_to_the_same_result_with_no_stale_flag(tmp_path: Path):
    path = record_run(tmp_path, calls(CALL), says("done"))
    model = replay_of(path)
    assert run_agent(model) == Succeeded("done")
    assert model.stale is None
    assert model.warnings == []


def test_eval_4_two_replays_give_identical_results(tmp_path: Path):
    path = record_run(tmp_path, calls(CALL), says("done"))
    first, second = replay_of(path), replay_of(path)
    assert run_agent(first) == run_agent(second) == Succeeded("done")
    assert first.stale == second.stale
    assert first.warnings == second.warnings


def test_eval_4_replayed_reply_keeps_text_calls_usage_and_cut_off(tmp_path: Path):
    reply = ModelResponse((TextPart("a"), CALL), Usage(7, 3), cut_off_at=99)
    model = replay_of(record_requests(tmp_path, (FIRST, reply)))
    assert asyncio.run(model.complete(FIRST)) == reply


def test_eval_4_recorder_passes_replies_through_and_measures_latency(tmp_path: Path):
    model = RecordingModel(ScriptedModel(says("x")), clock=ticks(10.0, 10.25))
    assert asyncio.run(model.complete(FIRST)) == says("x")
    path = tmp_path / "r.json"
    model.save(path, ())
    assert json.loads(path.read_text())["exchanges"][0]["reply"]["latency_ms"] == 250


def test_eval_4_recorder_reports_the_model_it_wraps():
    scripted = ScriptedModel()
    assert RecordingModel(scripted).spec == scripted.spec


def test_eval_4_recorder_does_not_record_a_failed_call(tmp_path: Path):
    model = RecordingModel(ScriptedModel(ModelError("transport", "down")), clock=lambda: 0.0)
    with pytest.raises(ModelError):
        asyncio.run(model.complete(FIRST))
    path = tmp_path / "r.json"
    model.save(path, ())
    assert json.loads(path.read_text())["exchanges"] == []


def test_eval_4_missing_recording_is_not_recorded(tmp_path: Path):
    with pytest.raises(NotRecorded):
        load_recording(tmp_path / "none.json")


@pytest.mark.parametrize("text", ["not json", '{"exchanges": [{"x": 1}]}', "[]"])
def test_eval_4_malformed_recording_error_names_the_file(tmp_path: Path, text: str):
    path = tmp_path / "bad-file.json"
    path.write_text(text)
    with pytest.raises(RecordingError, match=r"bad-file\.json"):
        load_recording(path)


# EVAL 5


def test_eval_5_a_different_tool_list_is_stale_and_ends_the_task_cleanly(tmp_path: Path):
    model = replay_of(record_run(tmp_path, calls(CALL), says("done")))
    assert isinstance(run_agent(model, tool="other"), Failed)
    assert model.stale is not None
    assert "turn 1" in model.stale


def test_eval_5_a_different_conversation_is_stale_on_the_turn_that_differs(tmp_path: Path):
    second = replace(FIRST, messages=(*FIRST.messages, UserMessage("more")))
    model = replay_of(record_requests(tmp_path, (FIRST, says("a")), (second, says("b"))))
    asyncio.run(model.complete(FIRST))
    with pytest.raises(ModelError):
        asyncio.run(model.complete(replace(second, messages=(UserMessage("other"),))))
    assert model.stale is not None
    assert "turn 2" in model.stale


def test_eval_5_asking_for_more_replies_than_recorded_is_stale(tmp_path: Path):
    model = replay_of(record_requests(tmp_path, (FIRST, says("one"))))
    asyncio.run(model.complete(FIRST))
    with pytest.raises(ModelError):
        asyncio.run(model.complete(FIRST))
    assert model.stale is not None


def test_eval_5_a_changed_system_prompt_alone_warns_and_replays(tmp_path: Path):
    path = record_run(tmp_path, calls(CALL), says("done"))
    model = replay_of(path)
    assert run_agent(model, prompt="a new prompt") == Succeeded("done")
    assert model.stale is None
    assert len(model.warnings) == 2
    assert "a new prompt" not in " ".join(model.warnings)


text = st.text(max_size=20)
tool_specs = st.builds(
    ToolSpec, text, text, st.dictionaries(st.text(max_size=5), st.integers(), max_size=3)
)


def _assistant(text: str) -> AssistantMessage:
    return AssistantMessage((TextPart(text),))


def _results(call_id: str, content: str, is_error: bool) -> ToolResultsMessage:
    return ToolResultsMessage((ToolResult(call_id, content, is_error),))


messages = st.one_of(
    st.builds(UserMessage, text),
    st.builds(_assistant, text),
    st.builds(_results, text, text, st.booleans()),
)
requests = st.builds(
    ModelRequest,
    text,
    st.lists(messages, max_size=3).map(tuple),
    st.lists(tool_specs, max_size=2).map(tuple),
)


@given(recorded=requests, sent=requests)
@settings(max_examples=80, deadline=None)
def test_eval_5_only_a_conversation_or_tool_change_is_stale(
    tmp_path_factory: pytest.TempPathFactory, recorded: ModelRequest, sent: ModelRequest
):
    path = record_requests(tmp_path_factory.mktemp("stale"), (recorded, says("one")))
    model = replay_of(path)
    differs = sent.messages != recorded.messages or sent.tools != recorded.tools
    if differs:
        with pytest.raises(ModelError):
            asyncio.run(model.complete(sent))
        assert model.stale is not None
    else:
        assert asyncio.run(model.complete(sent)) == says("one")
        assert model.stale is None
        assert len(model.warnings) == (sent.system != recorded.system)


# EVAL 11


KEY = Secret("hunter2-hunter2")


def attempt_save(
    tmp_path: Path, reply: ModelResponse, *secrets: Secret, request: ModelRequest = FIRST
) -> tuple[Path, HoldsSecret | None]:
    model = RecordingModel(ScriptedModel(reply), clock=lambda: 0.0)
    asyncio.run(model.complete(request))
    path = tmp_path / "out" / "deep" / "rec.json"
    try:
        model.save(path, secrets)
    except HoldsSecret as error:
        return path, error
    return path, None


def test_eval_11_save_creates_folders_and_writes_the_recording(tmp_path: Path):
    path, refused = attempt_save(tmp_path, says("fine"), KEY)
    assert refused is None
    assert path.exists()


def test_eval_11_recording_holds_the_prompt_hash_and_no_prompt_text_or_header(tmp_path: Path):
    path, _ = attempt_save(tmp_path, says("fine"), KEY)
    data = path.read_text().lower()
    assert "be helpful" not in data
    assert re.search(r"[0-9a-f]{64}", data)
    for word in ("authorization", "header", "http", "bearer"):
        assert word not in data


def test_eval_11_a_known_key_in_a_reply_is_not_saved(tmp_path: Path):
    path, refused = attempt_save(tmp_path, says(f"my key is {KEY.reveal()}"), KEY)
    assert refused is not None
    assert KEY.reveal() not in str(refused)
    assert not path.parent.exists()


def test_eval_11_a_known_key_in_a_tool_call_argument_is_not_saved(tmp_path: Path):
    reply = calls(ToolCall("c", "echo", {"a": [{"b": f"x{KEY.reveal()}"}]}))
    path, refused = attempt_save(tmp_path, reply, KEY)
    assert refused is not None
    assert not path.exists()


def test_eval_11_a_key_in_the_conversation_sent_is_not_saved(tmp_path: Path):
    request = replace(FIRST, messages=(UserMessage(KEY.reveal()),))
    _, refused = attempt_save(tmp_path, says("a"), KEY, request=request)
    assert refused is not None


@pytest.mark.parametrize(
    "spelling",
    ['pa"ss\\word é 123', 'pa\\"ss\\\\word \\u00e9 123', "pa%22ss%5Cword%20%C3%A9%20123"],
)
def test_eval_11_a_key_written_in_another_spelling_is_not_saved(tmp_path: Path, spelling: str):
    _, refused = attempt_save(tmp_path, says(f"see {spelling}"), Secret('pa"ss\\word é 123'))
    assert refused is not None


@pytest.mark.parametrize(
    "key",
    ["sk-" + "a1B2" * 6, "sk-ant-api03-" + "Xy_9-" * 5, "gsk_" + "q" * 20, "AIza" + "Z9-_" * 6],
)
def test_eval_11_provider_shaped_keys_are_refused_even_when_not_known(tmp_path: Path, key: str):
    _, refused = attempt_save(tmp_path, says(f"leaked {key}!"))
    assert refused is not None
    assert key not in str(refused)


@pytest.mark.parametrize(
    "ok",
    ["ask-about-the-weather-today", "the sk-1 task", "task-management-system-notes", "sk-short"],
)
def test_eval_11_ordinary_text_that_looks_a_little_like_a_key_is_saved(tmp_path: Path, ok: str):
    path, refused = attempt_save(tmp_path, says(ok))
    assert refused is None
    assert path.exists()


key_chars = st.text(
    st.sampled_from("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOP0123456789_-"),
    min_size=16,
    max_size=40,
)
surround = st.text(st.sampled_from(" .,:\n\"'()"), max_size=10)


@given(
    body=key_chars,
    prefix=st.sampled_from(["sk-", "sk-ant-", "gsk_", "AIza"]),
    before=surround,
    after=surround,
    as_argument=st.booleans(),
)
@settings(max_examples=60, deadline=None)
def test_eval_11_any_provider_shaped_key_blocks_the_save_and_is_never_quoted(
    tmp_path_factory: pytest.TempPathFactory,
    body: str,
    prefix: str,
    before: str,
    after: str,
    as_argument: bool,
):
    wrapped = f"{before}{prefix}{body}{after}"
    reply = calls(ToolCall("c", "t", {"k": wrapped})) if as_argument else says(wrapped)
    path, refused = attempt_save(tmp_path_factory.mktemp("k"), reply)
    assert refused is not None
    assert body not in str(refused)
    assert not path.exists()


known_values = st.text(
    st.characters(
        codec="utf-8", exclude_categories=["Cc", "Cs", "Zs", "Zl", "Zp", "Cf", "Co", "Cn"]
    ),
    min_size=8,
    max_size=30,
).filter(lambda s: s == s.strip() and s.isprintable())


@given(value=known_values, before=surround, after=surround)
@settings(max_examples=60, deadline=None)
def test_eval_11_any_known_secret_blocks_the_save_and_is_never_quoted(
    tmp_path_factory: pytest.TempPathFactory, value: str, before: str, after: str
):
    path, refused = attempt_save(
        tmp_path_factory.mktemp("s"), says(f"{before}{value}{after}"), Secret(value)
    )
    assert refused is not None
    assert value not in str(refused)
    assert not path.exists()


def test_eval_11_a_folder_in_a_recorded_reply_is_swapped_for_the_current_one_when_given(
    tmp_path: Path,
) -> None:
    case_folder, home_folder = "/tmp/case-a", "/tmp/home-a"
    reply = ModelResponse((TextPart(f"I listed {case_folder} and {home_folder}"),), Usage(1, 1))
    recorder = RecordingModel(
        ScriptedModel(reply), clock=lambda: 0.0, root=case_folder, home=home_folder
    )
    asyncio.run(recorder.complete(FIRST))
    path = tmp_path / "rec.json"
    recorder.save(path, ())

    def replayed(root: str | None, home: str | None) -> str:
        model = ReplayModel(load_recording(path), SPEC, root, home)
        (part,) = asyncio.run(model.complete(FIRST)).parts
        assert isinstance(part, TextPart)
        return part.text

    assert replayed("/tmp/case-b", "/tmp/home-b") == "I listed /tmp/case-b and /tmp/home-b"
    assert replayed("/tmp/case-b", None) == "I listed /tmp/case-b and {home}"
    assert replayed(None, "/tmp/home-b") == "I listed {case} and /tmp/home-b"
    assert replayed(None, None) == "I listed {case} and {home}"
