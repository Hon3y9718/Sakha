"""Acceptance tests for the agent event stream (docs/PLAN.md, REP 1-7)."""

import asyncio
import dataclasses
import logging
import uuid

import pytest

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ModelError, ToolCall
from agentos.core.reporter import (
    ApprovalAnswered,
    ApprovalAsked,
    ModelCalled,
    ModelSaid,
    ModelSaying,
    TaskFinished,
    TaskStarted,
    ToolFinished,
    ToolStarted,
)
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Cancelled, Channel, Failed, Succeeded, Task, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import Refused, Risky, ToolError, ToolOutput, ToolRegistry
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.reporter import RecordingReporter
from tests.support.tools import FakeTool

T0 = 1_766_000_000_000
SECRET = "sk-report-0123456789abcdef"


def run(
    model: ScriptedModel,
    tools: tuple[FakeTool, ...] = (),
    *,
    approver: ScriptedApprover | None = None,
    redactor: Redactor | None = None,
    agent: str = "main",
    fail: Exception | None = None,
    text: str = "do the thing",
):
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), text, clock)
    log = ListAuditLog()
    reporter = RecordingReporter(log, fail)
    ctx = AgentContext(
        approver or ScriptedApprover(), log, clock, redactor or Redactor([]), reporter, agent
    )
    loop = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10)
    status = asyncio.run(loop.run(task, (), ctx))
    return status, task, log, reporter


def call(call_id: str, name: str = "echo", **args: int) -> ToolCall:
    return ToolCall(call_id, name, dict(args))


def risky(name: str = "send", **kwargs: object) -> FakeTool:
    return FakeTool(name, assessment=Risky("sends a message"), **kwargs)  # type: ignore[arg-type]


# REP 1: nothing changes for code that does not ask for events


def test_rep_1_a_context_built_the_old_way_runs_and_reports_to_nobody() -> None:
    clock = FixedClock(Timestamp(T0))
    ctx = AgentContext(ScriptedApprover(), ListAuditLog(), clock, Redactor([]))
    assert ctx.agent == "main"
    ctx.reporter.report(
        TaskStarted(
            Task.new(UserId.local(), UserCommand(Channel.CLI), "x", clock).id, "main", 0, "x"
        )
    )


# REP 2: the events, in order


def test_rep_2_a_text_reply_gives_started_called_said_finished_with_step_numbers() -> None:
    status, task, _, reporter = run(ScriptedModel(says("hello there")), agent="inbox")
    assert status == Succeeded("hello there")
    assert reporter.events == [
        TaskStarted(task.id, "inbox", 0, "do the thing"),
        ModelCalled(task.id, "inbox", 1, 10, 5),
        ModelSaid(task.id, "inbox", 1, "hello there"),
        TaskFinished(task.id, "inbox", 1, Succeeded("hello there")),
    ]


def test_rep_2_a_safe_tool_call_is_started_and_finished_and_the_text_with_it_comes_first() -> None:
    echo = FakeTool("echo", output=ToolOutput("result-for-the-model", "audit-result", "got 3 rows"))
    model = ScriptedModel(calls(call("c1", x=1), text="Let me look."), says("done"))
    status, task, _, reporter = run(model, (echo,))
    assert status == Succeeded("done")
    assert reporter.events == [
        TaskStarted(task.id, "main", 0, "do the thing"),
        ModelCalled(task.id, "main", 1, 20, 8),
        ModelSaid(task.id, "main", 1, "Let me look."),
        ToolStarted(task.id, "main", 1, "c1", "echo", echo.describe({"x": 1})),
        ToolFinished(task.id, "main", 1, "c1", "echo", True, "got 3 rows"),
        ModelCalled(task.id, "main", 2, 10, 5),
        ModelSaid(task.id, "main", 2, "done"),
        TaskFinished(task.id, "main", 2, Succeeded("done")),
    ]


def test_rep_2_an_approved_call_shows_the_question_the_answer_and_then_the_result() -> None:
    send = risky()
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    _, task, _, reporter = run(
        ScriptedModel(calls(call("c1", "send")), says("sent")), (send,), approver=approver
    )
    summary = send.describe({})
    assert reporter.events[2:6] == [
        ToolStarted(task.id, "main", 1, "c1", "send", summary),
        ApprovalAsked(task.id, "main", 1, "c1", "send", summary, "sends a message"),
        ApprovalAnswered(task.id, "main", 1, "c1", ApprovalAnswer.APPROVED, ""),
        ToolFinished(task.id, "main", 1, "c1", "send", True, "ok"),
    ]


def test_rep_2_a_denial_with_a_comment_ends_the_call_with_the_comment_in_the_brief() -> None:
    approver = ScriptedApprover((ApprovalAnswer.DENIED, "use the other folder"))
    _, task, _, reporter = run(
        ScriptedModel(calls(call("c1", "send")), says("ok")), (risky(),), approver=approver
    )
    assert reporter.events[4:6] == [
        ApprovalAnswered(task.id, "main", 1, "c1", ApprovalAnswer.DENIED, "use the other folder"),
        ToolFinished(
            task.id, "main", 1, "c1", "send", False, "denied by the user: use the other folder"
        ),
    ]


def test_rep_2_a_call_nobody_can_approve_or_the_gate_refuses_ends_as_a_failed_call() -> None:
    _, _, _, no_approver = run(
        ScriptedModel(calls(call("c1", "send")), says("ok")),
        (risky(),),
        approver=ScriptedApprover(ApprovalAnswer.NO_APPROVER),
    )
    assert no_approver.events[4] == ApprovalAnswered(
        no_approver.events[0].task, "main", 1, "c1", ApprovalAnswer.NO_APPROVER, ""
    )
    assert isinstance(no_approver.events[5], ToolFinished)
    assert no_approver.events[5].ok is False
    _, _, _, unknown = run(ScriptedModel(calls(call("c1", "ghost")), says("ok")))
    started, finished = unknown.events[2], unknown.events[3]
    assert isinstance(started, ToolStarted)
    assert (started.call_id, started.tool) == ("c1", "ghost")
    assert isinstance(finished, ToolFinished)
    assert finished.ok is False
    assert "ghost" in finished.brief


def test_rep_2_a_tool_that_fails_gives_a_failed_call_with_its_message() -> None:
    boom = FakeTool("echo", output=ToolError("no such file"))
    _, _, _, reporter = run(ScriptedModel(calls(call("c1")), says("ok")), (boom,))
    finished = next(e for e in reporter.events if isinstance(e, ToolFinished))
    assert (finished.ok, finished.brief) == (False, "no such file")


def test_rep_2_a_call_the_gate_refuses_shows_the_tools_own_description_and_why() -> None:
    shell = FakeTool("shell", assessment=Refused("cwd is outside the allowed folders"))
    _, task, _, reporter = run(ScriptedModel(calls(call("c1", "shell")), says("ok")), (shell,))
    assert reporter.events[2:4] == [
        ToolStarted(task.id, "main", 1, "c1", "shell", shell.describe({})),
        ToolFinished(
            task.id, "main", 1, "c1", "shell", False, "cwd is outside the allowed folders"
        ),
    ]


def test_rep_2_a_tool_that_crashes_unexpectedly_ends_as_a_failed_call() -> None:
    crash = FakeTool("echo", output=RuntimeError("secret internals"))
    _, task, _, reporter = run(ScriptedModel(calls(call("c1")), says("ok")), (crash,))
    finished = next(e for e in reporter.events if isinstance(e, ToolFinished))
    assert finished == ToolFinished(
        task.id, "main", 1, "c1", "echo", False, "the tool failed unexpectedly"
    )
    assert "secret internals" not in repr(reporter.events)


def test_rep_2_a_cancelled_approval_ends_the_task_without_a_finished_call() -> None:
    approver = ScriptedApprover(ApprovalAnswer.CANCELLED)
    status, task, _, reporter = run(
        ScriptedModel(calls(call("c1", "send"))), (risky(),), approver=approver
    )
    assert status == Cancelled()
    assert reporter.kinds() == [
        "TaskStarted",
        "ModelCalled",
        "ToolStarted",
        "ApprovalAsked",
        "ApprovalAnswered",
        "TaskFinished",
    ]
    assert reporter.events[-1] == TaskFinished(task.id, "main", 1, Cancelled())


def test_rep_2_a_failed_model_call_ends_the_task_after_the_start() -> None:
    status, task, _, reporter = run(ScriptedModel(ModelError("rate_limited", "slow down")))
    assert status == Failed("model call failed: rate_limited")
    assert reporter.events == [
        TaskStarted(task.id, "main", 0, "do the thing"),
        TaskFinished(task.id, "main", 1, Failed("model call failed: rate_limited")),
    ]


def test_rep_2_the_approval_request_names_the_agent_that_is_asking() -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    run(
        ScriptedModel(calls(call("c1", "send")), says("ok")),
        (risky(),),
        approver=approver,
        agent="inbox",
    )
    assert approver.requests[0].agent == "inbox"
    assert isinstance(approver.requests[0].id, uuid.UUID)


# REP 3: nothing secret reaches the reporter


def test_rep_3_a_registered_secret_never_appears_in_any_event() -> None:
    redactor = Redactor([Secret(SECRET)])
    leaky = FakeTool(
        "echo",
        output=ToolOutput(f"found {SECRET}", f"audit {SECRET}", f"brief {SECRET}"),
    )
    send = risky()
    approver = ScriptedApprover((ApprovalAnswer.DENIED, f"use {SECRET} instead"))
    model = ScriptedModel(
        calls(call("c1"), call("c2", "send"), text=f"I will use {SECRET}"), says(f"done {SECRET}")
    )
    _, _, _, reporter = run(
        model, (leaky, send), approver=approver, redactor=redactor, text=f"my key is {SECRET}"
    )
    assert reporter.events
    assert SECRET not in repr(reporter.events)
    assert "[REDACTED]" in repr(reporter.events)


# REP 4: the log first, then the event


def test_rep_4_every_event_comes_after_the_audit_record_that_backs_it() -> None:
    echo = FakeTool("echo")
    approver = ScriptedApprover(ApprovalAnswer.APPROVED, (ApprovalAnswer.DENIED, "no"))
    model = ScriptedModel(
        calls(call("c1"), call("c2", "send"), call("c3", "send"), call("c4", "ghost")), says("end")
    )
    _, _, _, reporter = run(model, (echo, risky()), approver=approver)
    backing = {
        TaskStarted: {"task_started"},
        ModelCalled: {"model_call"},
        ModelSaid: {"model_call"},
        ModelSaying: set[str](),  # a streamed piece is no action: no audit record backs it (STR 3)
        ToolStarted: {"tool_called", "approval_requested", "tool_rejected"},
        ApprovalAsked: {"approval_requested"},
        ApprovalAnswered: {"approval_answered"},
        ToolFinished: {"tool_returned", "approval_answered", "tool_rejected"},
        TaskFinished: {"task_finished"},
    }
    assert len(reporter.last_audit_kind) == len(reporter.events)
    for event, last in zip(reporter.events, reporter.last_audit_kind, strict=True):
        assert last in backing[type(event)], (type(event).__name__, last)


# REP 5: a broken reporter changes nothing


def test_rep_5_a_reporter_that_raises_changes_neither_the_result_nor_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def scenario(fail: Exception | None):
        echo = FakeTool("echo")
        return run(ScriptedModel(calls(call("c1")), says("all done")), (echo,), fail=fail)

    ok_status, _, ok_log, _ = scenario(None)
    with caplog.at_level(logging.WARNING):
        bad_status, _, bad_log, bad_reporter = scenario(RuntimeError("boom with the model's words"))
    assert bad_status == ok_status == Succeeded("all done")
    assert [e.kind for e in bad_log.events] == [e.kind for e in ok_log.events]
    assert len(bad_reporter.events) > 3  # it was still given every event
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in messages
    assert "boom" not in messages
    assert "model's words" not in messages


# REP 6: the brief


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (ToolOutput("first line\nsecond line", "x", "Read 12 lines"), "Read 12 lines"),
        (ToolOutput("first line\nsecond line", "x"), "first line"),
        (ToolOutput("\n\n  spaced first  \nmore", "x"), "spaced first"),
        (ToolOutput("y" * 300, "x"), "y" * 100),
        (ToolOutput("", "x"), ""),
        (ToolOutput(f"has {SECRET} in it", "x"), "has [REDACTED] in it"),
    ],
)
def test_rep_6_the_brief_is_the_tools_own_or_the_first_line_cut_and_redacted(
    output: ToolOutput, expected: str
) -> None:
    echo = FakeTool("echo", output=output)
    _, _, _, reporter = run(
        ScriptedModel(calls(call("c1")), says("ok")), (echo,), redactor=Redactor([Secret(SECRET)])
    )
    finished = next(e for e in reporter.events if isinstance(e, ToolFinished))
    assert finished.brief == expected


# REP 7: events are only data


@pytest.mark.parametrize(
    "event_type",
    [
        TaskStarted,
        ModelCalled,
        ModelSaid,
        ToolStarted,
        ApprovalAsked,
        ApprovalAnswered,
        ToolFinished,
        TaskFinished,
    ],
)
def test_rep_7_events_are_frozen_and_hold_nothing_that_could_answer_or_change_anything(
    event_type: type,
) -> None:
    assert dataclasses.is_dataclass(event_type)
    assert event_type.__dataclass_params__.frozen  # type: ignore[attr-defined]
    held = {field.name for field in dataclasses.fields(event_type)}
    assert not held & {"approver", "audit", "ctx", "context", "reporter", "registry"}
    for field in dataclasses.fields(event_type):
        assert "Approver" not in str(field.type)
        assert "AuditLog" not in str(field.type)


def test_rep_2_a_call_to_a_tool_nobody_registered_is_shown_by_the_name_the_model_gave() -> None:
    _, _, _, reporter = run(ScriptedModel(calls(call("c1", "ghost")), says("end")))
    started = next(e for e in reporter.events if isinstance(e, ToolStarted))
    assert started.summary == "ghost"
