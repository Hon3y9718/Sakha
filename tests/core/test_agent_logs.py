"""Acceptance tests for the records an agent run logs (docs/PLAN.md, LOG 1 to 3)."""

import asyncio
import logging
import uuid

import pytest

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ModelError, ModelResponse, TextPart, ToolCall, Usage
from agentos.core.secrets import Redactor
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Succeeded,
    Task,
    TaskStatus,
    UserCommand,
)
from agentos.core.time import Timestamp
from agentos.core.tools import Risky, ToolError, ToolOutput, ToolRegistry
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.logs import LogCapture, capturing, data
from tests.support.model import ScriptedModel, Streamed, calls, says
from tests.support.tools import AskingTool, FakeTool

T0 = 1_766_000_000_000
SENTINEL = "ZQX-private-content-9981"


def run(
    model: ScriptedModel,
    tools: tuple[FakeTool, ...] = (),
    approver: ScriptedApprover | None = None,
    *,
    text: str = "do the thing",
    stream: bool = False,
    max_steps: int = 10,
    audit: ListAuditLog | None = None,
) -> tuple[TaskStatus, Task, LogCapture]:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), text, clock)
    ctx = AgentContext(
        approver or ScriptedApprover(),
        audit or ListAuditLog(),
        clock,
        Redactor([]),
        stream_text=stream,
    )
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), max_steps)
    with capturing() as capture:
        status = asyncio.run(agent.run(task, (), ctx))
    return status, task, capture


def call(call_id: str, name: str = "echo") -> ToolCall:
    return ToolCall(call_id, name, {"q": SENTINEL})


def shape(capture: LogCapture) -> list[tuple[str, int | None]]:
    return [
        (getattr(record, "event"), getattr(record, "step"))  # noqa: B009
        for record in capture.events()
    ]


# LOG 1: which records, in which order


def test_log_1_a_plain_reply_logs_the_task_the_step_the_model_call_and_the_end() -> None:
    status, _, capture = run(ScriptedModel(says("hello")))
    assert status == Succeeded("hello")
    assert shape(capture) == [
        ("task", None),
        ("agent_step", 1),
        ("model_call", 1),
        ("task", 1),
    ]
    start, step, model, end = capture.events()
    assert data(start) == {"phase": "start", "origin": "cli"}
    assert data(step) == {"step": 1}
    assert data(end) == {"phase": "end", "status": "succeeded"}
    fields = data(model)
    assert (fields["provider"], fields["model"]) == ("ollama", "scripted")
    assert (fields["tokens_in"], fields["tokens_out"]) == (10, 5)
    assert fields["result"] == "ok"
    assert fields["cost"] is None
    latency = fields["latency_ms"]
    assert isinstance(latency, int)
    assert latency >= 0
    assert set(fields) == {
        "provider",
        "model",
        "tokens_in",
        "tokens_out",
        "latency_ms",
        "result",
        "cost",
    }


def test_log_1_a_tool_call_is_logged_between_the_two_model_calls() -> None:
    _, _, capture = run(ScriptedModel(calls(call("c1")), says("done")), (FakeTool("echo"),))
    assert shape(capture) == [
        ("task", None),
        ("agent_step", 1),
        ("model_call", 1),
        ("tool_call", 1),
        ("agent_step", 2),
        ("model_call", 2),
        ("task", 2),
    ]
    (record,) = capture.named("tool_call")
    fields = data(record)
    assert (fields["tool"], fields["approval"], fields["result"]) == ("echo", "none", "ok")
    assert isinstance(fields["latency_ms"], int)
    assert set(fields) == {"tool", "approval", "result", "latency_ms"}


def risky(name: str = "send") -> FakeTool:
    return FakeTool(name, assessment=Risky("sends"))


@pytest.mark.parametrize(
    ("answer", "approval", "result"),
    [
        (ApprovalAnswer.APPROVED, "approved", "ok"),
        (ApprovalAnswer.DENIED, "denied", "denied"),
        (ApprovalAnswer.NO_APPROVER, "no_approver", "denied"),
    ],
)
def test_log_1_a_call_that_needed_approval_logs_how_the_user_answered_and_what_came_of_it(
    answer: ApprovalAnswer, approval: str, result: str
) -> None:
    model = ScriptedModel(calls(call("c1", "send")), says("done"))
    _, _, capture = run(model, (risky(),), ScriptedApprover(answer))
    (record,) = capture.named("tool_call")
    fields = data(record)
    assert (fields["approval"], fields["result"]) == (approval, result)
    assert (fields["latency_ms"] is None) == (result == "denied")


def test_log_1_a_call_the_gate_refuses_and_a_tool_that_fails_are_logged_as_such() -> None:
    failing = FakeTool("failing", output=ToolError("it broke"))
    crashing = FakeTool("crashing", output=RuntimeError("boom"))
    model = ScriptedModel(
        calls(call("c1", "ghost"), call("c2", "failing"), call("c3", "crashing")), says("done")
    )
    _, _, capture = run(model, (failing, crashing))
    results = [(data(r)["tool"], data(r)["result"]) for r in capture.named("tool_call")]
    assert results == [("ghost", "refused"), ("failing", "error"), ("crashing", "error")]


def test_log_1_a_cancelled_question_logs_a_cancelled_task_and_no_tool_call() -> None:
    model = ScriptedModel(calls(call("c1", "send")), says("never"))
    status, _, capture = run(model, (risky(),), ScriptedApprover(ApprovalAnswer.CANCELLED))
    assert status == Cancelled()
    assert capture.named("tool_call") == []
    assert data(capture.named("task")[-1]) == {"phase": "end", "status": "cancelled"}


def test_log_1_a_failed_model_call_logs_its_kind_and_a_failed_task_with_why() -> None:
    status, _, capture = run(ScriptedModel(ModelError("rate_limited", "slow down")))
    assert status == Failed("model call failed: rate_limited")
    (model,) = capture.named("model_call")
    fields = data(model)
    assert fields["result"] == "rate_limited"
    assert fields["tokens_in"] is None
    assert fields["tokens_out"] is None
    assert fields["cost"] is None
    assert data(capture.named("task")[-1]) == {
        "phase": "end",
        "status": "failed",
        "reason": "model call failed: rate_limited",
    }


def test_log_1_a_task_that_hits_the_step_limit_logs_a_failed_end() -> None:
    model = ScriptedModel(*[calls(call(f"c{n}")) for n in range(5)])
    status, _, capture = run(model, (FakeTool("echo"),), max_steps=2)
    assert status == Failed("step limit reached")
    assert data(capture.named("task")[-1])["reason"] == "step limit reached"
    assert len(capture.named("agent_step")) == 2


def test_log_1_a_streamed_reply_still_logs_one_model_call() -> None:
    reply = Streamed(ModelResponse((TextPart("hello there"),), Usage(1, 2)), ("hello ", "there"))
    _, _, capture = run(ScriptedModel(reply), stream=True)
    assert len(capture.named("model_call")) == 1
    assert data(capture.named("model_call")[0])["tokens_out"] == 2


def test_log_1_a_question_a_tool_asks_while_running_is_part_of_its_one_tool_call() -> None:
    model = ScriptedModel(calls(call("c1", "net")), says("done"))
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    _, _, capture = run(model, (AskingTool(),), approver)
    assert [data(r)["tool"] for r in capture.named("tool_call")] == ["net"]


# LOG 2: every record belongs to its task


def test_log_2_every_record_in_a_task_carries_its_task_user_and_agent_and_the_step() -> None:
    model = ScriptedModel(calls(call("c1")), says("done"))
    _, task, capture = run(model, (FakeTool("echo"),))
    assert capture.events()
    for record in capture.records:
        assert getattr(record, "task_id") == str(task.id)  # noqa: B009
        assert getattr(record, "user") == "local"  # noqa: B009
        assert getattr(record, "agent") == "main"  # noqa: B009
    steps = {getattr(r, "event"): getattr(r, "step") for r in capture.events()}  # noqa: B009
    assert steps["agent_step"] in (1, 2)


def test_log_2_after_the_task_nothing_is_bound_any_more() -> None:
    with capturing() as capture:
        run(ScriptedModel(says("hi")))
        logging.getLogger("agentos.other").info("later")
    assert capture.events()
    later = capture.records[-1]
    assert getattr(later, "task_id") is None  # noqa: B009


def test_log_2_two_tasks_running_together_log_under_their_own_ids() -> None:
    async def one(text: str, reply: str) -> Task:
        clock = FixedClock(Timestamp(T0))
        task = Task.new(UserId.local(), UserCommand(Channel.CLI), text, clock)
        ctx = AgentContext(ScriptedApprover(), ListAuditLog(), clock, Redactor([]))
        agent = ToolLoopAgent(
            ScriptedModel(says(reply), delay=0.02),
            ToolRegistry(),
            PermissionGate(PolicyConfig()),
            5,
        )
        await agent.run(task, (), ctx)
        return task

    async def both() -> list[Task]:
        return list(await asyncio.gather(one("a", "yes"), one("b", "no")))

    with capturing() as capture:
        first, second = asyncio.run(both())
    for task in (first, second):
        mine = [r for r in capture.events() if getattr(r, "task_id") == str(task.id)]  # noqa: B009
        assert [getattr(r, "event") for r in mine] == [  # noqa: B009
            "task",
            "agent_step",
            "model_call",
            "task",
        ]
    assert len(capture.events()) == 8


# LOG 3: no content


def test_log_3_no_record_holds_what_the_user_the_model_or_a_tool_said() -> None:
    echo = FakeTool("echo")
    model = ScriptedModel(
        calls(call("c1"), text=f"model words {SENTINEL}"), says(f"end {SENTINEL}")
    )
    _, _, capture = run(model, (echo,), text=f"user words {SENTINEL}")
    assert capture.records
    for record in capture.records:
        assert SENTINEL not in repr(record.__dict__)
        assert SENTINEL not in record.getMessage()


def test_log_3_a_failure_logs_the_kind_of_error_not_its_text() -> None:
    crashing = FakeTool("crashing", output=RuntimeError(f"details {SENTINEL}"))
    _, _, capture = run(
        ScriptedModel(calls(call("c1", "crashing"), text="x"), says("ok")), (crashing,)
    )
    assert [data(r)["result"] for r in capture.named("tool_call")] == ["error"]
    for record in capture.records:
        assert SENTINEL not in repr(record.__dict__)
    _, _, failing = run(ScriptedModel(ModelError("http", f"provider says {SENTINEL}")))
    assert [data(r)["result"] for r in failing.named("model_call")] == ["http"]
    for record in failing.records:
        assert SENTINEL not in repr(record.__dict__)


class SlowTool(FakeTool):
    """A tool that takes a little while, so its latency is something to see."""

    async def run(self, args: JsonObject) -> ToolOutput:
        await asyncio.sleep(0.06)
        return await super().run(args)


def test_log_1_a_task_the_audit_log_cannot_follow_logs_a_failed_end_and_why() -> None:
    status, _, capture = run(ScriptedModel(says("hi")), audit=ListAuditLog(fail_on="model_call"))
    assert status == Failed("audit log unavailable")
    assert data(capture.named("task")[-1]) == {
        "phase": "end",
        "status": "failed",
        "reason": "audit log unavailable",
    }


def test_log_1_the_latencies_are_in_milliseconds_and_measure_the_model_and_the_tool() -> None:
    model = ScriptedModel(calls(call("c1", "slow")), says("done"), delay=0.06)
    _, _, capture = run(model, (SlowTool("slow"),))
    tool_latency = data(capture.named("tool_call")[0])["latency_ms"]
    assert isinstance(tool_latency, int)
    assert 40 <= tool_latency < 3000
    for record in capture.named("model_call"):
        latency = data(record)["latency_ms"]
        assert isinstance(latency, int)
        assert 40 <= latency < 3000


def test_log_1_a_denied_or_refused_call_logs_the_tool_it_was_for() -> None:
    model = ScriptedModel(calls(call("c1", "send"), call("c2", "ghost")), says("done"))
    _, _, capture = run(model, (risky(),), ScriptedApprover(ApprovalAnswer.DENIED))
    seen = [
        (data(r)["tool"], data(r)["approval"], data(r)["result"])
        for r in capture.named("tool_call")
    ]
    assert seen == [("send", "denied", "denied"), ("ghost", "none", "refused")]


def test_log_1_a_tool_that_fails_after_approval_logs_the_approval_and_how_long_it_ran() -> None:
    failing = FakeTool("send", assessment=Risky("sends"), output=ToolError("broke"))
    crashing = FakeTool("send2", assessment=Risky("sends"), output=RuntimeError("boom"))
    model = ScriptedModel(calls(call("c1", "send"), call("c2", "send2")), says("done"))
    approver = ScriptedApprover(ApprovalAnswer.APPROVED, ApprovalAnswer.APPROVED)
    _, _, capture = run(model, (failing, crashing), approver)
    for record in capture.named("tool_call"):
        fields = data(record)
        assert (fields["approval"], fields["result"]) == ("approved", "error")
        assert isinstance(fields["latency_ms"], int)


def test_sched_6_a_task_started_by_an_order_logs_origin_order_not_its_name() -> None:
    clock = FixedClock(Timestamp(T0))
    task = Task.new(UserId.local(), FromOrder(uuid.uuid7(), "morning"), "do it", clock)
    ctx = AgentContext(ScriptedApprover(), ListAuditLog(), clock, Redactor([]))
    agent = ToolLoopAgent(
        ScriptedModel(says("hi")), ToolRegistry(), PermissionGate(PolicyConfig()), 5
    )
    with capturing() as capture:
        asyncio.run(agent.run(task, (), ctx))
    assert data(capture.events()[0]) == {"phase": "start", "origin": "order"}
