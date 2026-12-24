"""Acceptance tests for a tool asking about a network address (docs/PLAN.md, NET 1 to 3)."""

import asyncio

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ToolCall, ToolResultsMessage
from agentos.core.reporter import (
    ApprovalAnswered,
    ApprovalAsked,
    TaskFinished,
    ToolFinished,
    ToolStarted,
)
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled, Channel, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError, ToolRegistry
from tests.support.approval import HangingApprover, ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.reporter import RecordingReporter
from tests.support.tools import AskingTool, FakeTool, ProbeTool

T0 = 1_766_000_000_000
SECRET = "sk-network-0123456789abcdef"
NOTE = "this is an address on your own machine or network"


def call(call_id: str = "c1", name: str = "net") -> ToolCall:
    return ToolCall(call_id, name, {})


def run(
    model: ScriptedModel,
    tools: tuple[FakeTool, ...],
    approver: object,
    *,
    redactor: Redactor | None = None,
) -> tuple[TaskStatus, ListAuditLog, RecordingReporter, Task]:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "go", clock)
    log = ListAuditLog()
    reporter = RecordingReporter(log)
    ctx = AgentContext(approver, log, clock, redactor or Redactor([]), reporter)  # type: ignore[arg-type]
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)
    return asyncio.run(agent.run(task, (), ctx)), log, reporter, task


def kinds(log: ListAuditLog) -> list[str]:
    return [event.kind for event in log.events]


def result_text(model: ScriptedModel) -> str:
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    return results.results[0].content


# NET 2: the question and its record


def test_net_2_an_allowed_address_is_asked_audited_in_order_and_given_back_to_the_tool() -> None:
    tool = AskingTool()
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    model = ScriptedModel(calls(call()), says("done"))
    status, log, _, _ = run(model, (tool,), approver)
    assert status == Succeeded("done")
    assert "allowed=True" in result_text(model)
    assert kinds(log) == [
        "task_started",
        "model_call",
        "tool_called",
        "approval_requested",
        "approval_answered",
        "tool_returned",
        "model_call",
        "task_finished",
    ]
    asked = next(e for e in log.events if e.kind == "approval_requested")
    assert asked.detail == {
        "tool": "net",
        "summary": "let this command connect to example.com:443",
        "reason": "the sandbox blocked this address",
        "host": "example.com",
        "port": 443,
    }
    answered = next(e for e in log.events if e.kind == "approval_answered")
    assert (answered.outcome, answered.detail["answer"]) == ("ok", "approved")
    (request,) = approver.requests
    assert (request.tool, request.agent) == ("net", "main")
    assert request.summary == "let this command connect to example.com:443"
    assert request.reason == "the sandbox blocked this address"


def test_net_2_the_events_show_the_question_under_the_call_that_is_running() -> None:
    _, _, reporter, _ = run(
        ScriptedModel(calls(call()), says("done")),
        (AskingTool(),),
        ScriptedApprover(ApprovalAnswer.APPROVED),
    )
    shown = [type(e) for e in reporter.events]
    started = shown.index(ToolStarted)
    asked = shown.index(ApprovalAsked)
    answered = shown.index(ApprovalAnswered)
    finished = shown.index(ToolFinished)
    assert started < asked < answered < finished
    question = reporter.events[asked]
    assert isinstance(question, ApprovalAsked)
    assert (question.call_id, question.tool) == ("c1", "net")
    assert "example.com:443" in question.summary


def test_net_2_an_address_with_no_port_is_shown_without_one_and_a_note_is_added_to_the_reason() -> (
    None
):
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    tool = AskingTool(host="localhost", port=None, note=NOTE)
    _, log, _, _ = run(ScriptedModel(calls(call()), says("done")), (tool,), approver)
    (request,) = approver.requests
    assert request.summary == "let this command connect to localhost"
    assert request.reason == f"the sandbox blocked this address; {NOTE}"
    asked = next(e for e in log.events if e.kind == "approval_requested")
    assert "port" not in asked.detail
    assert asked.detail["host"] == "localhost"


def test_net_2_a_question_never_shows_a_secret_in_any_event() -> None:
    tool = AskingTool(host=f"{SECRET}.example.com")
    _, _, reporter, _ = run(
        ScriptedModel(calls(call()), says("done")),
        (tool,),
        ScriptedApprover(ApprovalAnswer.DENIED),
        redactor=Redactor([Secret(SECRET)]),
    )
    asked = [e for e in reporter.events if isinstance(e, ApprovalAsked)]
    assert asked
    assert "[REDACTED]" in asked[0].summary
    assert SECRET not in repr(reporter.events)


# NET 3: the answers


def test_net_3_a_denial_gives_false_and_the_comment_is_audited() -> None:
    model = ScriptedModel(calls(call()), says("done"))
    approver = ScriptedApprover((ApprovalAnswer.DENIED, "not that one"))
    _, log, reporter, _ = run(model, (AskingTool(),), approver)
    assert "allowed=False" in result_text(model)
    answered = next(e for e in log.events if e.kind == "approval_answered")
    assert (answered.outcome, answered.detail["answer"]) == ("denied", "denied")
    assert answered.detail["comment"] == "not that one"
    event = next(e for e in reporter.events if isinstance(e, ApprovalAnswered))
    assert (event.answer, event.comment) == (ApprovalAnswer.DENIED, "not that one")


def test_net_3_with_nobody_to_ask_the_answer_is_no_and_the_log_says_so() -> None:
    model = ScriptedModel(calls(call()), says("done"))
    _, log, _, _ = run(model, (AskingTool(),), ScriptedApprover(ApprovalAnswer.NO_APPROVER))
    assert "allowed=False" in result_text(model)
    answered = next(e for e in log.events if e.kind == "approval_answered")
    assert answered.detail["reason"] == "denied: no approver"
    assert answered.outcome == "denied"


def test_net_3_no_answer_in_time_is_a_no_that_is_audited_and_closes_the_question() -> None:
    model = ScriptedModel(calls(call()), says("done"))
    approver = HangingApprover()
    status, log, reporter, task = run(model, (AskingTool(timeout_secs=0.05),), approver)
    assert status == Succeeded("done")
    assert "allowed=False" in result_text(model)
    assert approver.cancelled
    answered = next(e for e in log.events if e.kind == "approval_answered")
    assert answered.outcome == "denied"
    assert answered.detail == {
        "answer": "denied",
        "user": "local",
        "channel": "cli",
        "reason": "no answer in time",
    }
    event = next(e for e in reporter.events if isinstance(e, ApprovalAnswered))
    assert (event.answer, event.comment) == (ApprovalAnswer.DENIED, "no answer in time")
    assert (event.task, event.agent, event.step, event.call_id) == (task.id, "main", 1, "c1")


def test_net_3_cancelling_the_question_ends_the_task_before_the_tool_goes_on() -> None:
    tool = AskingTool()
    model = ScriptedModel(calls(call()), says("never reached"))
    status, log, reporter, _ = run(model, (tool,), ScriptedApprover(ApprovalAnswer.CANCELLED))
    assert status == Cancelled()
    assert not tool.finished
    assert "tool_returned" not in kinds(log)
    assert len(model.requests) == 1
    assert isinstance(reporter.events[-1], TaskFinished)
    assert log.events[-1].detail == {"status": "cancelled", "reason": "cancelled by user"}


# NET 1: the asker belongs to the call that is running


def test_net_1_every_tool_call_gets_its_own_asker_even_after_another_call_failed() -> None:
    probe = ProbeTool()
    failing = FakeTool("failing", output=ToolError("x"))
    model = ScriptedModel(
        calls(call("c1", "probe"), call("c2", "failing"), call("c3", "probe")), says("done")
    )
    run(model, (probe, failing), ScriptedApprover())
    first, second = probe.askers
    assert first is not None
    assert second is not None
    assert first is not second


def test_net_1_two_tasks_running_together_never_see_each_others_asker() -> None:
    async def one(answer: ApprovalAnswer) -> tuple[ScriptedModel, ScriptedApprover]:
        registry = ToolRegistry()
        registry.register(AskingTool())
        clock = FixedClock(Timestamp(T0))
        task = Task.new(UserId.local(), UserCommand(Channel.CLI), "go", clock)
        approver = ScriptedApprover(answer)
        model = ScriptedModel(calls(call()), says("done"), delay=0.05)
        ctx = AgentContext(approver, ListAuditLog(), clock, Redactor([]))
        agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)
        await agent.run(task, (), ctx)
        return model, approver

    async def both() -> list[tuple[ScriptedModel, ScriptedApprover]]:
        return list(await asyncio.gather(one(ApprovalAnswer.APPROVED), one(ApprovalAnswer.DENIED)))

    (yes_model, yes_approver), (no_model, no_approver) = asyncio.run(both())
    assert "allowed=True" in result_text(yes_model)
    assert "allowed=False" in result_text(no_model)
    assert len(yes_approver.requests) == len(no_approver.requests) == 1
    assert yes_approver.requests[0].task != no_approver.requests[0].task
