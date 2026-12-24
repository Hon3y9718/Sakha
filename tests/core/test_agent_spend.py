"""Acceptance tests for the cost of model calls and the daily limit in the agent (SRV 20, 21)."""

import asyncio
from decimal import Decimal

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.config import PolicyConfig, Price
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ModelError, ModelSpec, ToolCall
from agentos.core.pricing import SpendMeter
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, Failed, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import ToolRegistry
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.logs import capturing, data
from tests.support.model import ScriptedModel, calls, says
from tests.support.tools import FakeTool

DAY0 = 20_000 * 86_400_000
SCRIPTED = ModelSpec.parse("ollama:scripted")
# A "says" reply uses 15 tokens and a "calls" reply 28, so they cost $0.015 and $0.028.
PRICES = {SCRIPTED: Price(input=Decimal(1000), output=Decimal(1000))}


def echo_call(call_id: str) -> ToolCall:
    return ToolCall(call_id, "echo", {})


def make(
    model: ScriptedModel, limit: str | None, prices: dict[ModelSpec, Price] | None = None
) -> tuple[ToolLoopAgent, AgentContext, Task, SpendMeter]:
    registry = ToolRegistry()
    registry.register(FakeTool("echo"))
    clock = FixedClock(Timestamp(DAY0 + 1000))
    meter = SpendMeter(
        PRICES if prices is None else prices, None if limit is None else Decimal(limit), clock
    )
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 10, meter=meter)
    ctx = AgentContext(ScriptedApprover(), ListAuditLog(), clock, Redactor([]))
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "do the thing", clock)
    return agent, ctx, task, meter


def run(agent: ToolLoopAgent, ctx: AgentContext, task: Task) -> TaskStatus:
    return asyncio.run(agent.run(task, (), ctx))


def test_srv_20_a_priced_model_call_logs_its_cost_and_adds_it_to_todays_spend() -> None:
    agent, ctx, task, meter = make(ScriptedModel(says("hi")), "1.00")
    with capturing() as capture:
        assert run(agent, ctx, task) == Succeeded("hi")
    (record,) = capture.named("model_call")
    assert data(record)["cost"] == 0.015
    assert meter.spent_today == Decimal("0.015")


def test_srv_20_a_failed_model_call_has_no_cost() -> None:
    error = ModelError("http", "boom")
    agent, ctx, task, meter = make(ScriptedModel(error), "1.00")
    with capturing() as capture:
        run(agent, ctx, task)
    (record,) = capture.named("model_call")
    assert data(record)["cost"] is None
    assert meter.spent_today == 0


def test_srv_21_a_running_task_stops_before_the_next_model_call_when_the_limit_is_reached() -> None:
    model = ScriptedModel(calls(echo_call("c1")), calls(echo_call("c2")), says("never"))
    agent, ctx, task, meter = make(model, "0.04")  # the second call takes spend to $0.056
    status = run(agent, ctx, task)
    assert isinstance(status, Failed)
    assert "spend limit of $0.04" in status.reason
    assert len(model.requests) == 2
    assert meter.spent_today == Decimal("0.056")


def test_srv_21_a_task_that_starts_over_the_limit_makes_no_model_call() -> None:
    model = ScriptedModel(says("never"))
    agent, ctx, task, _ = make(model, "0")
    status = run(agent, ctx, task)
    assert isinstance(status, Failed)
    assert "spend limit" in status.reason
    assert model.requests == []


def test_srv_21_a_model_with_no_price_makes_no_call_and_the_reason_names_it() -> None:
    model = ScriptedModel(says("never"))
    agent, ctx, task, _ = make(model, "1.00", prices={})
    status = run(agent, ctx, task)
    assert isinstance(status, Failed)
    assert "no price for ollama:scripted" in status.reason
    assert model.requests == []


def test_srv_21_a_model_switched_to_later_is_held_to_the_same_limit() -> None:
    first = ScriptedModel(says("never"))
    agent, ctx, task, _ = make(first, "0")
    second = ScriptedModel(says("never"))
    status = run(agent.with_model(second), ctx, task)
    assert isinstance(status, Failed)
    assert second.requests == []


def test_srv_21_the_failure_is_written_to_the_audit_log_with_its_reason() -> None:
    agent, ctx, task, _ = make(ScriptedModel(says("never")), "0")
    run(agent, ctx, task)
    assert isinstance(ctx.audit, ListAuditLog)
    finished = [e for e in ctx.audit.events if e.kind == "task_finished"]
    assert "spend limit" in str(finished[-1].detail["reason"])


def test_srv_20_with_no_limit_a_priced_call_logs_its_cost_and_an_unpriced_model_still_runs() -> (
    None
):
    agent, ctx, task, _ = make(ScriptedModel(says("hi")), None)
    with capturing() as capture:
        assert run(agent, ctx, task) == Succeeded("hi")
    assert data(capture.named("model_call")[0])["cost"] == 0.015
    agent, ctx, task, _ = make(ScriptedModel(says("hi")), None, prices={})
    with capturing() as capture:
        assert run(agent, ctx, task) == Succeeded("hi")
    assert data(capture.named("model_call")[0])["cost"] is None


def test_srv_21_an_agent_given_its_own_instructions_is_held_to_the_same_limit() -> None:
    model = ScriptedModel(says("never"))
    agent, ctx, task, _ = make(model, "0")
    status = run(agent.with_system_prompt("project notes and skills"), ctx, task)
    assert isinstance(status, Failed)
    assert model.requests == []
