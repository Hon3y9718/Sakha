"""Acceptance tests for the agents panel logic (docs/PLAN.md, CHAT 26, 28 and 29)."""

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.agents import AgentRow, Agents, AgentState
from agentos.core.approval import ApprovalAnswer
from agentos.core.ids import TaskId
from agentos.core.reporter import (
    AgentEvent,
    ApprovalAnswered,
    ApprovalAsked,
    ModelSaid,
    TaskFinished,
    TaskStarted,
)
from agentos.core.task import Cancelled, Failed, Succeeded, TaskStatus

NAMES = ("main", "mail", "web")


def started(task: TaskId, agent: str = "main") -> TaskStarted:
    return TaskStarted(task, agent, 0, "do it")


def asked(task: TaskId, agent: str = "main") -> ApprovalAsked:
    return ApprovalAsked(task, agent, 1, "c1", "shell", "ls", "risky")


def answered(task: TaskId, agent: str = "main") -> ApprovalAnswered:
    return ApprovalAnswered(task, agent, 1, "c1", ApprovalAnswer.APPROVED, "")


def finished(task: TaskId, status: TaskStatus, agent: str = "main") -> TaskFinished:
    return TaskFinished(task, agent, 2, status)


def states(agents: Agents) -> dict[str, AgentState]:
    return {row.name: row.state for row in agents.rows()}


def feed(*events: AgentEvent) -> Agents:
    agents = Agents()
    for event in events:
        agents.report(event)
    return agents


# CHAT 26: rows and states


def test_chat_26_main_is_there_first_and_idle_before_any_event() -> None:
    assert Agents().rows() == (AgentRow("main", AgentState.IDLE),)


def test_chat_26_a_task_moves_main_through_running_waiting_running_done() -> None:
    task = TaskId.new()
    agents = Agents()
    seen: list[AgentState] = []
    for event in (started(task), asked(task), answered(task), finished(task, Succeeded("ok"))):
        agents.report(event)
        seen.append(states(agents)["main"])
    assert seen == [
        AgentState.RUNNING,
        AgentState.WAITING,
        AgentState.RUNNING,
        AgentState.DONE,
    ]


def test_chat_26_a_failed_task_is_failed_and_a_cancelled_one_is_idle() -> None:
    first, second = TaskId.new(), TaskId.new()
    agents = feed(started(first), finished(first, Failed("boom")))
    assert states(agents)["main"] is AgentState.FAILED
    agents.report(started(second))
    agents.report(finished(second, Cancelled()))
    assert states(agents)["main"] is AgentState.IDLE


def test_chat_26_a_new_task_after_done_runs_again() -> None:
    first, second = TaskId.new(), TaskId.new()
    agents = feed(started(first), finished(first, Succeeded("ok")), started(second))
    assert states(agents)["main"] is AgentState.RUNNING


def test_chat_26_a_second_agent_is_listed_after_main_with_its_own_state() -> None:
    task, other = TaskId.new(), TaskId.new()
    agents = feed(started(other, "mail"), started(task), asked(other, "mail"))
    assert agents.rows() == (
        AgentRow("main", AgentState.RUNNING),
        AgentRow("mail", AgentState.WAITING),
    )


def test_chat_26_other_events_do_not_change_the_state() -> None:
    task = TaskId.new()
    agents = feed(started(task), ModelSaid(task, "main", 1, "hi"))
    assert states(agents)["main"] is AgentState.RUNNING


def test_chat_26_a_name_with_a_hidden_character_is_written_out() -> None:
    agents = feed(started(TaskId.new(), "ma\u202eil"))
    assert agents.rows()[1].name == "ma\\u{202E}il"


def test_chat_26_an_agent_first_seen_by_a_plain_event_is_listed_as_idle() -> None:
    agents = feed(ModelSaid(TaskId.new(), "mail", 1, "hi"))
    assert agents.rows()[1] == AgentRow("mail", AgentState.IDLE)


# CHAT 28: the hint line


def test_chat_28_hint_is_empty_with_only_the_idle_main_agent() -> None:
    assert Agents().hint() == ""


def test_chat_28_hint_counts_running_agents_and_those_needing_you() -> None:
    a, b, c = TaskId.new(), TaskId.new(), TaskId.new()
    agents = feed(started(a), started(b, "mail"), started(c, "web"), asked(b, "mail"))
    assert agents.hint() == "3 agents running · 1 need you"


def test_chat_28_hint_says_one_agent_in_the_singular() -> None:
    assert feed(started(TaskId.new())).hint() == "1 agent running · 0 need you"


def test_chat_28_hint_is_empty_again_when_everything_has_finished() -> None:
    task = TaskId.new()
    agents = feed(started(task), finished(task, Succeeded("ok")))
    assert agents.hint() == ""


# CHAT 29: routing


def test_chat_29_each_event_lands_in_its_agents_transcript_in_order() -> None:
    a, b = TaskId.new(), TaskId.new()
    events = [started(a), started(b, "mail"), asked(b, "mail"), answered(b, "mail")]
    agents = feed(*events)
    assert agents.events("main") == (events[0],)
    assert agents.events("mail") == tuple(events[1:])


def test_chat_29_an_agent_with_no_events_has_an_empty_transcript() -> None:
    assert Agents().events("nobody") == ()


@given(st.lists(st.tuples(st.sampled_from(NAMES), st.integers(0, 2)), max_size=60))
def test_chat_29_property_interleaved_events_keep_per_agent_order_and_never_cross(
    plan: list[tuple[str, int]],
) -> None:
    tasks = {(name, n): TaskId.new() for name in NAMES for n in range(3)}
    events = [
        ModelSaid(tasks[name, n], name, step, f"{name}{n}-{step}")
        for step, (name, n) in enumerate(plan)
    ]
    agents = feed(*events)
    for name in NAMES:
        assert agents.events(name) == tuple(e for e in events if e.agent == name)
