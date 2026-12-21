"""Acceptance tests for the agent loop (docs/PLAN.md, AG 1, 2, 7, 8, 10, 12, 14-17 and AUD 1)."""

import asyncio
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.audit import Actor
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import (
    AssistantMessage,
    Message,
    ModelError,
    ModelErrorKind,
    TextPart,
    ToolCall,
    ToolResultsMessage,
    ToolSpec,
    UserMessage,
)
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Channel, Failed, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError, ToolOutput, ToolRegistry
from agentos.store.audit import SqliteAuditLog
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.tools import FakeTool

T0 = 1_766_000_000_000
USER_TEXT = "do the thing"


def run_task(
    model: ScriptedModel,
    tools: tuple[FakeTool, ...] = (),
    *,
    audit: ListAuditLog | None = None,
    redactor: Redactor | None = None,
    max_steps: int = 10,
    history: tuple[Message, ...] = (),
) -> tuple[TaskStatus, Task, ListAuditLog]:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), USER_TEXT, clock)
    log = audit or ListAuditLog()
    ctx = AgentContext(ScriptedApprover(), log, clock, redactor or Redactor([]))
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), max_steps)
    return asyncio.run(agent.run(task, history, ctx)), task, log


def call(call_id: str, name: str = "echo", **args: int) -> ToolCall:
    return ToolCall(call_id, name, dict(args))


# AG 1


def test_ag_1_a_text_only_reply_ends_the_task_with_that_text() -> None:
    history: tuple[Message, ...] = (
        UserMessage("earlier question"),
        AssistantMessage((TextPart("earlier answer"),)),
    )
    model = ScriptedModel(says("hello there"))
    status, _, _ = run_task(model, history=history)
    assert status == Succeeded("hello there")
    (request,) = model.requests
    assert request.messages == (*history, UserMessage(USER_TEXT))
    assert request.system


# AG 2


def test_ag_2_a_safe_tool_runs_and_its_result_goes_back_to_the_model() -> None:
    echo = FakeTool("echo", output=ToolOutput("result-for-the-model", "full-audit-result"))
    model = ScriptedModel(calls(call("c1", x=1)), says("all done"))
    status, _, _ = run_task(model, (echo,))
    assert status == Succeeded("all done")
    assert echo.ran_with == [{"x": 1}]
    _, second = model.requests
    assert second.messages[-2] == AssistantMessage((call("c1", x=1),))
    results = second.messages[-1]
    assert isinstance(results, ToolResultsMessage)
    (result,) = results.results
    assert (result.call_id, result.is_error) == ("c1", False)
    assert "result-for-the-model" in result.content


# AG 10


def test_ag_10_several_calls_in_one_reply_run_in_order() -> None:
    order: list[str] = []
    tools = tuple(FakeTool(name, order=order) for name in ("a", "b", "c"))
    reply = calls(call("c1", "b"), call("c2", "c"), call("c3", "a"))
    model = ScriptedModel(reply, says("done"))
    run_task(model, tools)
    assert order == ["b", "c", "a"]
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    assert [r.call_id for r in results.results] == ["c1", "c2", "c3"]


# AG 7


def test_ag_7_a_model_that_never_stops_calling_tools_is_cut_off_at_the_step_limit() -> None:
    model = ScriptedModel(*[calls(call(f"c{i}")) for i in range(6)])
    status, _, log = run_task(model, (FakeTool("echo"),), max_steps=3)
    assert status == Failed("step limit reached")
    assert len(model.requests) == 3
    assert (log.events[-1].kind, log.events[-1].outcome) == ("task_finished", "error")


# AG 8


@pytest.mark.parametrize("kind", ["auth", "rate_limited", "http", "malformed", "transport"])
def test_ag_8_a_failing_model_call_reports_only_the_kind_of_error(kind: ModelErrorKind) -> None:
    model = ScriptedModel(ModelError(kind, "provider said: bad key sk-leaked-123456"))
    status, _, _ = run_task(model)
    assert status == Failed(f"model call failed: {kind}")


# AG 12


def test_ag_12_the_model_is_offered_exactly_the_registered_tools() -> None:
    tools = (FakeTool("alpha"), FakeTool("beta"))
    model = ScriptedModel(says("hi"))
    run_task(model, tools)
    expected = tuple(ToolSpec(t.name, t.description, t.input_schema) for t in tools)
    assert model.requests[0].tools == expected


# AG 14


@pytest.mark.parametrize(
    ("failure", "shown", "hidden"),
    [
        (ToolError("cannot read that file"), "cannot read that file", None),
        (RuntimeError("internal detail"), "the tool failed unexpectedly", "internal detail"),
    ],
)
def test_ag_14_a_failing_tool_gives_the_model_an_error_and_the_task_carries_on(
    failure: Exception, shown: str, hidden: str | None
) -> None:
    broken = FakeTool("echo", output=failure)
    model = ScriptedModel(calls(call("c1")), says("recovered"))
    status, _, _ = run_task(model, (broken,))
    assert status == Succeeded("recovered")
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    (result,) = results.results
    assert result.is_error
    assert shown in result.content
    assert hidden is None or hidden not in result.content


# AG 15


def test_ag_15_a_call_the_gate_rejects_gives_the_model_an_error_and_the_task_carries_on() -> None:
    echo = FakeTool("echo")
    model = ScriptedModel(calls(call("c1", "ghost")), says("ok"))
    status, _, log = run_task(model, (echo,))
    assert status == Succeeded("ok")
    assert echo.ran_with == []
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    (result,) = results.results
    assert result.is_error
    assert "ghost" in result.content
    rejected = [e for e in log.events if e.kind == "tool_rejected"]
    assert [e.outcome for e in rejected] == ["denied"]


# AG 16


@given(st.text(alphabet="0123456789abcdef", min_size=16, max_size=32))
def test_ag_16_secrets_never_go_back_to_the_model_or_into_the_reply(tail: str) -> None:
    secret = "K" + tail
    leaky = FakeTool("leaky", output=ToolOutput(f"token={secret}", f"token={secret}"))
    failing = FakeTool("failing", output=ToolError(f"cannot use {secret}"))
    model = ScriptedModel(
        calls(call("c1", "leaky"), call("c2", "failing")),
        says(f"the token is {secret}"),
    )
    status, _, _ = run_task(model, (leaky, failing), redactor=Redactor([Secret(secret)]))
    assert status == Succeeded("the token is [REDACTED]")
    assert all(secret not in repr(request) for request in model.requests[1:])
    assert "[REDACTED]" in repr(model.requests[1])


# AUD 1


def test_aud_1_the_audit_trail_records_every_step_in_order_with_who_what_and_when() -> None:
    echo = FakeTool("echo", output=ToolOutput("for the model", "full audit text"))
    model = ScriptedModel(calls(call("c1", x=1)), says("done"))
    status, task, log = run_task(model, (echo,))
    assert status == Succeeded("done")

    assert [e.kind for e in log.events] == [
        "task_started",
        "model_call",
        "tool_called",
        "tool_returned",
        "model_call",
        "task_finished",
    ]
    for event in log.events:
        assert (event.user, event.task, event.at) == (task.user, task.id, Timestamp(T0))
        assert event.actor == Actor("agent", "tool-loop")
        assert event.outcome == "ok"
    first_call = log.events[1].detail
    assert (first_call["model"], first_call["tokens_in"], first_call["tokens_out"]) == (
        "ollama:scripted",
        20,
        8,
    )
    assert isinstance(first_call["latency_ms"], int)
    assert log.events[2].detail == {"tool": "echo", "args": {"x": 1}}
    assert log.events[3].detail["output"] == "full audit text"
    assert log.events[0].detail == {"input": USER_TEXT}


# AG 17


@pytest.mark.parametrize("unwritable", ["task_started", "model_call", "tool_called"])
def test_ag_17_when_an_event_cannot_be_recorded_the_action_does_not_run(unwritable: str) -> None:
    echo = FakeTool("echo")
    model = ScriptedModel(calls(call("c1")), says("done"))
    status, _, _ = run_task(model, (echo,), audit=ListAuditLog(fail_on=unwritable))
    assert status == Failed("audit log unavailable")
    assert echo.ran_with == []
    assert len(model.requests) == (0 if unwritable == "task_started" else 1)


def test_aud_1_a_rejected_call_and_failing_tools_are_recorded_with_what_went_wrong() -> None:
    tools = (
        FakeTool("refuses", output=ToolError("cannot read that file")),
        FakeTool("crashes", output=RuntimeError("internal detail")),
    )
    reply = calls(call("c1", "ghost"), call("c2", "refuses"), call("c3", "crashes"))
    _, _, log = run_task(ScriptedModel(reply, says("done")), tools)

    rejected, refused, crashed = (
        e for e in log.events if e.kind in ("tool_rejected", "tool_returned")
    )
    assert (rejected.outcome, rejected.detail["tool"]) == ("denied", "ghost")
    assert "ghost" in str(rejected.detail["reason"])
    assert (refused.outcome, refused.detail) == (
        "error",
        {"tool": "refuses", "output": "cannot read that file"},
    )
    assert (crashed.outcome, crashed.detail) == (
        "error",
        {"tool": "crashes", "error": "RuntimeError"},
    )


def test_aud_1_a_failed_task_records_why_it_failed() -> None:
    _, _, log = run_task(ScriptedModel(ModelError("auth")))
    finished = log.events[-1]
    assert (finished.kind, finished.outcome) == ("task_finished", "error")
    assert finished.detail == {"status": "failed", "reason": "model call failed: auth"}


def test_aud_1_the_model_call_records_how_long_it_took_in_milliseconds() -> None:
    _, _, log = run_task(ScriptedModel(says("slow"), delay=0.05))
    latency = log.events[1].detail["latency_ms"]
    assert isinstance(latency, int)
    assert 40 <= latency < 2000


def test_aud_1_the_loop_writes_a_complete_trail_into_the_real_audit_log(tmp_path: Path) -> None:
    log = SqliteAuditLog(tmp_path / "audit.db", Redactor([]))
    registry = ToolRegistry()
    registry.register(FakeTool("echo"))
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), USER_TEXT, clock)
    ctx = AgentContext(ScriptedApprover(), log, clock, Redactor([]))
    agent = ToolLoopAgent(
        ScriptedModel(calls(call("c1")), says("done")),
        registry,
        PermissionGate(PolicyConfig()),
        max_steps=5,
    )
    assert asyncio.run(agent.run(task, (), ctx)) == Succeeded("done")
    stored = log.for_task(task.id)
    assert [e.kind for e in stored] == [
        "task_started",
        "model_call",
        "tool_called",
        "tool_returned",
        "model_call",
        "task_finished",
    ]
    assert len({e.id for e in stored}) == len(stored)


def test_aud_1_a_returned_result_and_a_finished_task_are_recorded_in_full() -> None:
    echo = FakeTool("echo", output=ToolOutput("for the model", "full audit text"))
    _, _, log = run_task(ScriptedModel(calls(call("c1")), says("done")), (echo,))
    returned = next(e for e in log.events if e.kind == "tool_returned")
    assert returned.detail == {"tool": "echo", "output": "full audit text"}
    assert log.events[-1].detail == {"status": "succeeded"}
