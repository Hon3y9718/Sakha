"""Acceptance tests for approvals that wait for the user's devices (docs/PLAN.md, SRV 11 to 15)."""

import asyncio
import time
import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer, ApprovalRequest, UserChannel
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.models import ToolCall, ToolResultsMessage
from agentos.core.pending import Answerer, AnswerResult, PendingApprovals
from agentos.core.secrets import Redactor
from agentos.core.task import Cancelled, Channel, Succeeded, Task, TaskStatus, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import Risky, ToolRegistry
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.support.tools import FakeTool
from tests.tools.test_runner import client, request

T0 = 1_766_000_000_000
PHONE = Answerer(UserId.local(), UserChannel.PHONE, "umesh-phone")
DESKTOP = Answerer(UserId.local(), UserChannel.DESKTOP, "mac")


class Run:
    """One task in the real agent loop, asking for approval through `pending`."""

    def __init__(self, pending: PendingApprovals, timeout: float | None = None) -> None:
        self.tool = FakeTool("send", assessment=Risky("sends mail"))
        self.model = ScriptedModel(calls(ToolCall("c1", "send", {})), says("done"))
        registry = ToolRegistry()
        registry.register(self.tool)
        clock = FixedClock(Timestamp(T0))
        self.task = Task.new(UserId.local(), UserCommand(Channel.CLI), "go", clock)
        self.log = ListAuditLog()
        ctx = AgentContext(pending, self.log, clock, Redactor([]), approval_timeout_secs=timeout)
        agent = ToolLoopAgent(self.model, registry, PermissionGate(PolicyConfig()), 10)
        self.work: asyncio.Task[TaskStatus] = asyncio.ensure_future(agent.run(self.task, (), ctx))

    @property
    def tool_message(self) -> str:
        results = self.model.requests[1].messages[-1]
        assert isinstance(results, ToolResultsMessage)
        return results.results[0].content

    def answered(self) -> dict[str, object]:
        event = next(e for e in self.log.events if e.kind == "approval_answered")
        return {"outcome": event.outcome, **event.detail}


async def waiting(pending: PendingApprovals, count: int = 1) -> None:
    for _ in range(1000):
        if len(pending.pending()) >= count:
            return
        await asyncio.sleep(0.001)
    raise AssertionError("no request reached the pending list")


async def stop(run: Run) -> None:
    run.work.cancel()
    await run.work


def test_srv_11_a_request_waits_on_the_list_with_what_the_dialog_shows() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        assert (shown.tool, shown.reason, shown.agent) == ("send", "sends mail", "main")
        assert shown.summary == "run send with {}"
        assert shown.task == run.task.id
        assert not run.tool.ran_with  # nothing runs while nobody has answered
        await stop(run)

    asyncio.run(scenario())


def test_srv_13_the_first_answer_decides_and_the_audit_names_user_channel_and_device() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        assert pending.answer(shown.id, PHONE, ApprovalAnswer.APPROVED) is AnswerResult.ACCEPTED
        assert pending.pending() == ()
        assert await run.work == Succeeded("done")
        assert run.tool.ran_with == [{}]
        assert run.answered() == {
            "outcome": "ok",
            "answer": "approved",
            "user": "local",
            "channel": "phone",
            "device": "umesh-phone",
        }

    asyncio.run(scenario())


def test_srv_13_a_second_answer_changes_nothing_and_says_it_came_too_late() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        pending.answer(shown.id, DESKTOP, ApprovalAnswer.DENIED, "not now")
        late = pending.answer(shown.id, PHONE, ApprovalAnswer.APPROVED)
        assert late is AnswerResult.ALREADY_DECIDED
        assert await run.work == Succeeded("done")
        assert not run.tool.ran_with
        assert run.tool_message == "denied by the user: not now"
        assert run.answered()["device"] == "mac"

    asyncio.run(scenario())


def test_srv_13_an_answer_to_an_unknown_request_changes_nothing_and_says_so() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        unknown = pending.answer(uuid.uuid7(), PHONE, ApprovalAnswer.APPROVED)
        assert unknown is AnswerResult.UNKNOWN
        assert len(pending.pending()) == 1
        await stop(run)

    asyncio.run(scenario())


@pytest.mark.parametrize("answer", [ApprovalAnswer.NO_APPROVER, ApprovalAnswer.CANCELLED])
def test_srv_15_a_device_can_only_approve_or_deny(answer: ApprovalAnswer) -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        with pytest.raises(ValueError, match="approve or deny"):
            pending.answer(shown.id, PHONE, answer)
        assert len(pending.pending()) == 1
        await stop(run)

    asyncio.run(scenario())


def test_srv_14_no_answer_in_time_is_a_no_that_names_no_device_and_leaves_the_list() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending, timeout=0.05)
        await waiting(pending)
        (shown,) = pending.pending()
        assert await run.work == Succeeded("done")
        assert pending.pending() == ()
        assert not run.tool.ran_with
        assert "denied" in run.tool_message
        assert run.answered() == {
            "outcome": "denied",
            "answer": "denied",
            "user": "local",
            "reason": "no answer in time",
        }
        late = pending.answer(shown.id, PHONE, ApprovalAnswer.APPROVED)
        assert late is AnswerResult.ENDED

    asyncio.run(scenario())


def test_srv_14_without_a_time_limit_a_request_keeps_waiting() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        await asyncio.sleep(0.1)
        assert not run.work.done()
        assert len(pending.pending()) == 1
        await stop(run)

    asyncio.run(scenario())


def test_srv_14_the_commands_time_limit_stands_still_while_a_device_decides() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        user, task = UserId.local(), Run(PendingApprovals()).task.id

        async def ask(host: str, port: int | None) -> bool:
            asked = ApprovalRequest(uuid.uuid7(), task, user, "shell", host, "blocked")
            return (await pending.request(asked)).answer is ApprovalAnswer.APPROVED

        async def device() -> None:
            await waiting(pending)
            await asyncio.sleep(1.0)  # longer than the command's own 0.5 s
            pending.answer(pending.pending()[0].id, PHONE, ApprovalAnswer.APPROVED)

        helper = asyncio.ensure_future(device())
        report = await client("ask").run(request(), timeout=0.5, on_domain=ask)
        await helper
        assert not report.timed_out
        assert report.stdout == "answer=True id=q1"

    started = time.monotonic()
    asyncio.run(scenario())
    assert time.monotonic() - started >= 1.0


def test_srv_15_cancelling_a_task_ends_its_requests_as_not_approved_and_spares_others() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        mine, other = Run(pending), Run(pending)
        await waiting(pending, 2)
        mine_id = pending.pending()[0].id
        pending.cancel_task(mine.task.id)
        assert pending.answer(mine_id, PHONE, ApprovalAnswer.APPROVED) is AnswerResult.ENDED
        assert await mine.work == Cancelled()
        assert not mine.tool.ran_with
        assert mine.answered() == {"outcome": "denied", "answer": "cancelled", "user": "local"}
        assert [r.task for r in pending.pending()] == [other.task.id]
        await stop(other)

    asyncio.run(scenario())


def test_srv_15_stopping_the_server_cancels_every_request() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        runs = [Run(pending), Run(pending)]
        await waiting(pending, 2)
        pending.cancel_all()
        assert [await r.work for r in runs] == [Cancelled(), Cancelled()]
        assert pending.pending() == ()
        assert not any(r.tool.ran_with for r in runs)

    asyncio.run(scenario())


def test_srv_15_a_task_that_is_cancelled_leaves_the_list_and_late_answers_are_refused() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        run.work.cancel()
        assert await run.work == Cancelled()
        assert pending.pending() == ()
        assert pending.answer(shown.id, PHONE, ApprovalAnswer.APPROVED) is AnswerResult.ENDED
        assert not run.tool.ran_with

    asyncio.run(scenario())


EVENTS = ["approve", "deny", "cancel_task", "cancel_all", "timeout"]


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(EVENTS), st.integers(0, 2)), max_size=12))
def test_srv_15_property_the_first_end_decides_and_only_a_first_approval_approves(
    steps: list[tuple[str, int]],
) -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        runs = [Run(pending) for _ in range(3)]
        await waiting(pending, 3)
        request_ids = {r.task: r.id for r in pending.pending()}
        first: dict[int, str] = {}  # how each run's request ended first
        for kind, index in steps:
            run = runs[index]
            match kind:
                case "approve" | "deny":
                    answer = ApprovalAnswer.APPROVED if kind == "approve" else ApprovalAnswer.DENIED
                    result = pending.answer(request_ids[run.task.id], PHONE, answer)
                    assert (result is AnswerResult.ACCEPTED) == (index not in first)
                    first.setdefault(index, kind)
                case "cancel_task":
                    pending.cancel_task(run.task.id)
                    first.setdefault(index, kind)
                case "cancel_all":
                    pending.cancel_all()
                    for i in range(3):
                        first.setdefault(i, kind)
                case _:
                    run.work.cancel()
                    first.setdefault(index, kind)
            for _ in range(5):
                await asyncio.sleep(0)
            waiting_tasks = {p.task for p in pending.pending()}
            assert {runs[i].task.id for i in first}.isdisjoint(waiting_tasks)
        for i, run in enumerate(runs):
            if i not in first:
                run.work.cancel()
            await asyncio.gather(run.work, return_exceptions=True)
            assert bool(run.tool.ran_with) == (first.get(i) == "approve")
        assert pending.pending() == ()

    asyncio.run(scenario())


def test_web_17_a_closed_request_remembers_which_channel_answered_it() -> None:
    async def scenario() -> None:
        pending = PendingApprovals(FixedClock(Timestamp(T0)))
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        assert pending.asked_at(shown.id) == Timestamp(T0)
        pending.answer(shown.id, PHONE, ApprovalAnswer.DENIED)
        assert pending.how_ended(shown.id) == (AnswerResult.ALREADY_DECIDED, UserChannel.PHONE)
        assert pending.how_ended(uuid.uuid4()) == (AnswerResult.UNKNOWN, None)
        await run.work

    asyncio.run(scenario())


def test_web_17_a_cancelled_request_has_no_answering_channel() -> None:
    async def scenario() -> None:
        pending = PendingApprovals()
        run = Run(pending)
        await waiting(pending)
        (shown,) = pending.pending()
        pending.cancel_all()
        assert pending.how_ended(shown.id) == (AnswerResult.ENDED, None)
        await run.work

    asyncio.run(scenario())
