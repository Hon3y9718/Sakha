"""Acceptance tests for a client's task waiting for the user's yes (docs/PLAN.md, CONN 55, 56)."""

import asyncio

import pytest

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ToolCall
from agentos.core.reporter import ApprovalAsked, TaskFinished
from agentos.core.secrets import Redactor
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    Sender,
    Succeeded,
    Task,
    TaskStatus,
    UserCommand,
)
from agentos.core.time import Timestamp
from agentos.core.tools import Risky, ToolRegistry
from tests.support.approval import HangingApprover, ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.reporter import RecordingReporter
from tests.support.tools import FakeTool

T0 = 1_766_000_000_000
ROBOT = Sender("robot", DeviceKind.CLIENT)
PROMPT = "summarise my week\nthen " + "x" * 400


def run(
    model: ScriptedModel,
    approver: ScriptedApprover | HangingApprover,
    sender: Sender | None = ROBOT,
    tools: tuple[FakeTool, ...] = (),
) -> tuple[TaskStatus, ListAuditLog, RecordingReporter]:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.API, sender), PROMPT, clock)
    log, reporter = ListAuditLog(), RecordingReporter()
    ctx = AgentContext(
        approver, log, clock, Redactor([]), reporter=reporter, approval_timeout_secs=0.05
    )
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)
    return asyncio.run(agent.run(task, (), ctx)), log, reporter


def test_conn_55_a_yes_lets_the_clients_task_start_and_the_user_sees_the_whole_prompt() -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    status, _, reporter = run(ScriptedModel(says("done")), approver)
    assert status == Succeeded("done")
    (asked,) = approver.requests
    shown = "Start a task from robot: " + escape_for_display(PROMPT)
    assert (asked.tool, asked.summary) == ("start_client_task", shown)
    assert "robot" in asked.reason
    assert [e.summary for e in reporter.events if isinstance(e, ApprovalAsked)] == [shown]


@pytest.mark.parametrize(
    "approver",
    [
        ScriptedApprover(ApprovalAnswer.DENIED),
        ScriptedApprover(ApprovalAnswer.NO_APPROVER),
        HangingApprover(),
    ],
    ids=["no", "nobody to ask", "no answer in time"],
)
def test_conn_55_anything_but_a_yes_refuses_the_task_before_the_model_is_called(
    approver: ScriptedApprover | HangingApprover,
) -> None:
    model = ScriptedModel()
    status, log, _ = run(model, approver)
    assert isinstance(status, Failed)
    assert status.reason.startswith("refused")
    assert model.requests == []
    kinds = [e.kind for e in log.events]
    assert kinds[-3:] == ["approval_requested", "approval_answered", "task_finished"]
    assert "model_call" not in kinds


def test_conn_55_a_cancel_while_waiting_ends_the_task_cancelled_with_nothing_run() -> None:
    model = ScriptedModel()
    status, _, reporter = run(model, ScriptedApprover(ApprovalAnswer.CANCELLED))
    assert status == Cancelled()
    assert model.requests == []
    assert isinstance(reporter.events[-1], TaskFinished)


def test_conn_55_a_device_task_and_a_chat_task_start_without_the_question() -> None:
    for sender in (Sender("phone", DeviceKind.DEVICE), None):
        approver = ScriptedApprover()
        status, _, _ = run(ScriptedModel(says("hi")), approver, sender)
        assert status == Succeeded("hi")
        assert approver.requests == []


def test_conn_56_inside_an_approved_client_task_a_risky_step_asks_again() -> None:
    tool = FakeTool("send_it", assessment=Risky("it sends something"))
    model = ScriptedModel(calls(ToolCall("c1", "send_it", {})), says("done"))
    approver = ScriptedApprover(ApprovalAnswer.APPROVED, ApprovalAnswer.DENIED)
    status, _, _ = run(model, approver, tools=(tool,))
    assert status == Succeeded("done", "run send_it with {}")
    assert [r.tool for r in approver.requests] == ["start_client_task", "send_it"]
    assert tool.ran_with == []


def test_conn_56_a_refused_step_in_a_client_task_ends_it_denied_with_what_was_refused() -> None:
    tool = FakeTool("send_it", assessment=Risky("it sends something"))
    model = ScriptedModel(calls(ToolCall("c1", "send_it", {})), says("please confirm"))
    approver = ScriptedApprover(ApprovalAnswer.APPROVED, ApprovalAnswer.DENIED)
    status, log, _ = run(model, approver, tools=(tool,))
    assert isinstance(status, Succeeded)
    assert status.reply == "please confirm"
    assert status.denied == "run send_it with {}"
    finished = log.events[-1]
    assert finished.kind == "task_finished"
    assert finished.detail == {"status": "denied", "reason": "run send_it with {}"}
    assert finished.outcome == "denied"


def test_conn_56_a_client_task_the_user_refused_nothing_in_is_not_denied() -> None:
    tool = FakeTool("send_it", assessment=Risky("it sends something"))
    model = ScriptedModel(calls(ToolCall("c1", "send_it", {})), says("sent"))
    approver = ScriptedApprover(ApprovalAnswer.APPROVED, ApprovalAnswer.APPROVED)
    status, log, _ = run(model, approver, tools=(tool,))
    assert status == Succeeded("sent")
    assert log.events[-1].detail == {"status": "succeeded"}


def test_conn_56_a_refused_step_in_a_task_from_the_user_own_device_stays_succeeded() -> None:
    tool = FakeTool("send_it", assessment=Risky("it sends something"))
    model = ScriptedModel(calls(ToolCall("c1", "send_it", {})), says("not sent"))
    status, _, _ = run(
        model, ScriptedApprover(ApprovalAnswer.DENIED), Sender("phone", DeviceKind.DEVICE), (tool,)
    )
    assert status == Succeeded("not sent")


def test_conn_55_the_start_question_says_who_starts_the_task_and_escapes_the_prompt() -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    run(ScriptedModel(says("done")), approver)
    (asked,) = approver.requests
    assert asked.summary == "Start a task from robot: " + escape_for_display(PROMPT)
    assert "\n" not in asked.summary
