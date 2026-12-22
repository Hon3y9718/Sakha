"""Acceptance tests for streamed replies in the agent loop (docs/PLAN.md, STR 3 to 5)."""

import asyncio
import dataclasses
import itertools

import pytest

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ModelError, ModelResponse, TextPart, ToolCall, Usage
from agentos.core.reporter import (
    ModelCalled,
    ModelSaid,
    ModelSaying,
    TaskFinished,
    TaskStarted,
    ToolFinished,
    ToolStarted,
)
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled, Channel, Failed, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import ToolRegistry
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, Streamed
from tests.support.reporter import RecordingReporter
from tests.support.tools import FakeTool

T0 = 1_766_000_000_000
SECRET = "sk-stream-0123456789abcdef"
USAGE = Usage(10, 5)


def reply(*parts: str | ToolCall) -> ModelResponse:
    return ModelResponse(tuple(TextPart(p) if isinstance(p, str) else p for p in parts), USAGE)


def streams(text: str, *cuts: int) -> Streamed:
    """A reply of `text` handed over in pieces cut at the given positions."""
    edges = [0, *cuts, len(text)]
    return Streamed(reply(text), tuple(text[a:b] for a, b in itertools.pairwise(edges)))


def run(
    model: ScriptedModel,
    *,
    stream: bool = True,
    tools: tuple[FakeTool, ...] = (),
    fail: Exception | None = None,
    agent_name: str = "main",
) -> tuple[TaskStatus, ListAuditLog, RecordingReporter, Task]:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "go", clock)
    log = ListAuditLog()
    reporter = RecordingReporter(log, fail)
    ctx = AgentContext(
        ScriptedApprover(ApprovalAnswer.APPROVED),
        log,
        clock,
        Redactor([Secret(SECRET)]),
        reporter,
        agent_name,
        stream_text=stream,
    )
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)
    return asyncio.run(agent.run(task, (), ctx)), log, reporter, task


def said(reporter: RecordingReporter) -> str:
    return "".join(e.text for e in reporter.events if isinstance(e, ModelSaying))


# STR 3 and 4: what is reported, and when


def test_str_4_without_the_flag_the_model_gets_no_listener_and_no_pieces_are_reported() -> None:
    model = ScriptedModel(streams("Hello there", 5))
    status, _, reporter, _ = run(model, stream=False)
    assert status == Succeeded("Hello there")
    assert model.listened == [False]
    assert not any(isinstance(e, ModelSaying) for e in reporter.events)
    assert [type(e) for e in reporter.events] == [TaskStarted, ModelCalled, ModelSaid, TaskFinished]


def test_str_3_with_the_flag_the_pieces_come_first_then_the_audit_record_then_the_whole_text() -> (
    None
):
    long_text = "x" * 60 + " and then the rest of the reply"
    model = ScriptedModel(streams(long_text, 20, 40))
    status, log, reporter, _ = run(model)
    assert status == Succeeded(long_text)
    assert model.listened == [True]
    kinds = [type(e) for e in reporter.events]
    first_saying = kinds.index(ModelSaying)
    assert kinds[:first_saying] == [TaskStarted]
    assert set(kinds[first_saying : kinds.index(ModelCalled)]) == {ModelSaying}
    assert kinds[kinds.index(ModelCalled) :] == [ModelCalled, ModelSaid, TaskFinished]
    assert said(reporter) == long_text
    said_event = next(e for e in reporter.events if isinstance(e, ModelSaid))
    assert said_event.text == long_text
    # the pieces were reported before the model_call record existed; everything else after it
    sayings = [
        last
        for e, last in zip(reporter.events, reporter.last_audit_kind, strict=True)
        if isinstance(e, ModelSaying)
    ]
    assert set(sayings) == {"task_started"}
    assert [e.kind for e in log.events].count("model_call") == 1


def test_str_3_the_end_that_was_kept_back_is_reported_before_the_audit_record() -> None:
    model = ScriptedModel(streams("short reply", 3))
    status, _, reporter, _ = run(model)
    assert status == Succeeded("short reply")
    assert said(reporter) == "short reply"
    kinds = [type(e) for e in reporter.events]
    assert kinds.index(ModelSaying) < kinds.index(ModelCalled)


def test_str_3_text_before_a_tool_call_streams_and_then_the_tool_runs() -> None:
    call = ToolCall("c1", "echo", {})
    first = Streamed(
        reply("Let me look at the folder first, then I will read a file.", call),
        ("Let me look at the folder first, ", "then I will read a file."),
    )
    model = ScriptedModel(first, streams("All done, the folder is empty and nothing needs doing."))
    status, _, reporter, _ = run(model, tools=(FakeTool("echo"),))
    assert status == Succeeded("All done, the folder is empty and nothing needs doing.")
    kinds = [type(e) for e in reporter.events]
    assert kinds.index(ModelSaying) < kinds.index(ModelSaid) < kinds.index(ToolStarted)
    assert kinds.index(ToolFinished) < len(kinds) - kinds[::-1].index(ModelSaying)


def test_str_3_a_reply_of_only_tool_calls_reports_no_pieces_and_no_said() -> None:
    call = ToolCall("c1", "echo", {})
    model = ScriptedModel(Streamed(reply(call), ()), streams("fine, all finished here ok"))
    _, _, reporter, _ = run(model, tools=(FakeTool("echo"),))
    assert model.listened == [True, True]
    first_call_events = reporter.events[: [type(e) for e in reporter.events].index(ToolStarted)]
    assert not any(isinstance(e, ModelSaying | ModelSaid) for e in first_call_events)


# STR 5: no secret anywhere


def test_str_5_a_secret_in_the_streamed_text_is_never_in_an_event_or_the_log_at_any_cut() -> None:
    text = f"The key is {SECRET}, so keep it safe and do not share it with anyone."
    for cut in range(len(text) + 1):
        status, log, reporter, _ = run(ScriptedModel(streams(text, cut)))
        assert SECRET not in repr(reporter.events), cut
        assert SECRET not in repr(log.events), cut
        assert SECRET not in repr(status), cut
        assert said(reporter) == text.replace(SECRET, "[REDACTED]"), cut


def test_str_5_a_secret_cut_into_many_small_pieces_is_never_shown() -> None:
    text = f"x {SECRET} y"
    model = ScriptedModel(Streamed(reply(text), tuple(text)))
    status, log, reporter, _ = run(model)
    assert said(reporter) == "x [REDACTED] y"
    assert SECRET not in repr((status, log.events, reporter.events))


def test_str_5_cancelling_mid_stream_gives_cancelled_and_never_shows_the_kept_back_end() -> None:
    start = "x" * 100 + " the key starts "
    pieces = (start, SECRET[:12])
    model = ScriptedModel(Streamed(reply(start + SECRET), pieces, hang=True))
    registry = ToolRegistry()
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "go", clock)
    log = ListAuditLog()
    reporter = RecordingReporter(log)
    ctx = AgentContext(
        ScriptedApprover(), log, clock, Redactor([Secret(SECRET)]), reporter, stream_text=True
    )
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)

    async def go() -> TaskStatus:
        work = asyncio.create_task(agent.run(task, (), ctx))
        for _ in range(100):
            if len(model.requests) == 1 and said(reporter):
                break
            await asyncio.sleep(0.01)
        work.cancel()
        return await work

    status = asyncio.run(go())
    assert status == Cancelled()
    assert said(reporter).startswith("x" * 50)
    assert SECRET[:6] not in said(reporter)
    assert not any(isinstance(e, ModelSaid) for e in reporter.events)
    assert isinstance(reporter.events[-1], TaskFinished)
    assert "model_call" not in [e.kind for e in log.events]


def test_str_5_a_model_error_mid_stream_fails_the_task_the_same_way_and_hides_the_end() -> None:
    start = "y" * 100 + " the key starts "
    model = ScriptedModel(
        Streamed(reply(start), (start, SECRET[:12]), fail=ModelError("transport", "dropped"))
    )
    status, _, reporter, _ = run(model)
    assert status == Failed("model call failed: transport")
    assert SECRET[:6] not in said(reporter)
    assert said(reporter).startswith("y" * 50)
    assert not any(isinstance(e, ModelSaid) for e in reporter.events)


def test_str_5_a_reporter_that_raises_while_pieces_arrive_changes_nothing() -> None:
    text = "z" * 80 + " and the rest of it"
    good, good_log, _, _ = run(ScriptedModel(streams(text, 30)))
    bad, bad_log, reporter, _ = run(ScriptedModel(streams(text, 30)), fail=RuntimeError("boom"))
    assert bad == good == Succeeded(text)
    assert [e.kind for e in bad_log.events] == [e.kind for e in good_log.events]
    assert said(reporter) == text  # it was still given every piece


def test_str_3_the_new_event_is_frozen_data_like_the_others() -> None:
    assert dataclasses.is_dataclass(ModelSaying)
    assert ModelSaying.__dataclass_params__.frozen  # type: ignore[attr-defined]


@pytest.mark.parametrize("stream", [False, True])
def test_str_4_the_final_reply_and_the_audit_trail_are_the_same_with_or_without_streaming(
    stream: bool,
) -> None:
    text = f"plain answer {SECRET}"
    model = ScriptedModel(streams(text, 5))
    status, log, reporter, _ = run(model, stream=stream)
    assert model.listened == [stream]
    assert any(isinstance(e, ModelSaying) for e in reporter.events) is stream
    assert status == Succeeded("plain answer [REDACTED]")
    assert [e.kind for e in log.events] == ["task_started", "model_call", "task_finished"]


def test_str_3_every_piece_carries_the_task_the_agent_and_the_step_it_belongs_to() -> None:
    call = ToolCall("c1", "echo", {})
    first = Streamed(reply("a" * 60 + " first", call), ("a" * 60, " first"))
    second = streams("b" * 60 + " second", 30)
    model = ScriptedModel(first, second)
    _, _, reporter, task = run(model, tools=(FakeTool("echo"),), agent_name="research")
    sayings = [e for e in reporter.events if isinstance(e, ModelSaying)]
    assert {e.task for e in sayings} == {task.id}
    assert {e.agent for e in sayings} == {"research"}
    steps = [e.step for e in sayings]
    assert (steps[0], steps[-1]) == (1, 2)
    assert set(steps) == {1, 2}
    # the kept-back end is reported with the same fields as the pieces before it
    assert sayings[-1].text.endswith("second")
