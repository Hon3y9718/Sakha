"""Acceptance tests for the permission gate (docs/PLAN.md, GATE 1-6, 9 and 11)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import PolicyConfig
from agentos.core.gate import Allow, GateDecision, NeedsApproval, PermissionGate, Reject
from agentos.core.models import ToolCall
from agentos.core.tools import (
    BuiltIn,
    External,
    Refused,
    Risk,
    Risky,
    Safe,
    ToolError,
    ToolRegistry,
)
from tests.support.tools import FakeTool


def decide(tool: FakeTool, policy: PolicyConfig = PolicyConfig()) -> GateDecision:  # noqa: B008
    registry = ToolRegistry()
    registry.register(tool)
    return PermissionGate(policy).decide(registry, ToolCall("call-1", tool.name, {"path": "x"}))


# GATE 1


def test_gate_1_a_tool_that_is_not_registered_is_rejected_by_name() -> None:
    gate = PermissionGate(PolicyConfig())
    empty = gate.decide(ToolRegistry(), ToolCall("c1", "ghost", {}))
    other = ToolRegistry()
    other.register(FakeTool("known"))
    elsewhere = gate.decide(other, ToolCall("c2", "ghost", {}))
    for decision in (empty, elsewhere):
        assert isinstance(decision, Reject)
        assert "ghost" in decision.reason


# GATE 2


@pytest.mark.parametrize("assessment", [Safe(), ToolError("cannot tell")])
def test_gate_2_an_untrusted_external_tool_needs_approval_whatever_it_claims(
    assessment: Risk | Exception,
) -> None:
    tool = FakeTool("lookup", External("github"), assessment)
    for policy in (PolicyConfig(), PolicyConfig(trusted_external=("another-server",))):
        decision = decide(tool, policy)
        assert isinstance(decision, NeedsApproval)
        assert "github" in decision.reason
    assert tool.assess_calls == 0


# GATE 3


@pytest.mark.parametrize("error", [ToolError("bad"), ValueError("bad"), KeyError("bad")])
def test_gate_3_a_failing_risk_check_needs_approval_and_the_error_does_not_escape(
    error: Exception,
) -> None:
    decision = decide(FakeTool(assessment=error))
    assert isinstance(decision, NeedsApproval)
    assert "risk evaluation failed" in decision.reason


# GATE 4


def test_gate_4_a_risky_tool_needs_approval_with_its_own_reason() -> None:
    assert decide(FakeTool(assessment=Risky("overwrites a file"))) == NeedsApproval(
        "overwrites a file"
    )


def test_gate_4_risk_is_judged_from_the_actual_arguments_of_the_call() -> None:
    tool = FakeTool("write_file", assessment=Risky("overwrites"))
    registry = ToolRegistry()
    registry.register(tool)
    PermissionGate(PolicyConfig()).decide(registry, ToolCall("c1", "write_file", {"path": "a.txt"}))
    assert tool.assessed_args == [{"path": "a.txt"}]


# GATE 5


def test_gate_5_a_safe_built_in_tool_listed_as_always_risky_needs_approval() -> None:
    decision = decide(FakeTool("tool"), PolicyConfig(always_risky=("tool",)))
    assert isinstance(decision, NeedsApproval)
    assert "config" in decision.reason


# GATE 6


def test_gate_6_a_safe_built_in_tool_is_allowed() -> None:
    assert decide(FakeTool(), PolicyConfig(always_risky=("other",))) == Allow()


def test_gate_6_a_trusted_external_tool_is_judged_like_a_built_in() -> None:
    policy = PolicyConfig(trusted_external=("github",))
    assert decide(FakeTool("lookup", External("github")), policy) == Allow()
    risky = FakeTool("lookup", External("github"), Risky("sends a message"))
    assert decide(risky, policy) == NeedsApproval("sends a message")


# GATE 9

NAMES = ("a", "b", "c")
SERVERS = ("s1", "s2")
ASSESSMENTS = {"safe": Safe(), "risky": Risky("why"), "raises": RuntimeError("boom")}

tools = st.dictionaries(
    st.sampled_from(NAMES),
    st.tuples(st.sampled_from([None, *SERVERS]), st.sampled_from(sorted(ASSESSMENTS))),
)


@given(
    tools,
    st.sets(st.sampled_from(NAMES)),
    st.sets(st.sampled_from(SERVERS)),
    st.sampled_from([*NAMES, "missing"]),
)
def test_gate_9_a_call_is_allowed_only_when_every_check_passes(
    registered: dict[str, tuple[str | None, str]],
    always_risky: set[str],
    trusted: set[str],
    called: str,
) -> None:
    registry = ToolRegistry()
    for name, (server, outcome) in registered.items():
        source = External(server) if server else BuiltIn()
        registry.register(FakeTool(name, source, ASSESSMENTS[outcome]))
    policy = PolicyConfig(always_risky=tuple(always_risky), trusted_external=tuple(trusted))

    decision = PermissionGate(policy).decide(registry, ToolCall("id", called, {}))

    should_allow = (
        called in registered
        and (registered[called][0] is None or registered[called][0] in trusted)
        and registered[called][1] == "safe"
        and called not in always_risky
    )
    assert isinstance(decision, Allow) is should_allow
    if called not in registered:
        assert isinstance(decision, Reject)


# GATE 11


def test_gate_11_a_refused_call_is_rejected_with_its_reason_even_if_the_tool_is_always_risky() -> (
    None
):
    tool = FakeTool("shell", assessment=Refused("cwd is outside the allowed folders"))
    for policy in (PolicyConfig(), PolicyConfig(always_risky=("shell",))):
        decision = decide(tool, policy)
        assert decision == Reject("cwd is outside the allowed folders")


def test_gate_11_an_untrusted_external_tool_still_needs_approval_and_is_not_asked() -> None:
    tool = FakeTool("lookup", External("github"), Refused("no"))
    assert isinstance(decide(tool), NeedsApproval)
    assert tool.assess_calls == 0


def test_gate_11_a_refused_call_is_never_allowed_by_any_policy() -> None:
    policy = PolicyConfig(trusted_external=("github",))
    for source in (BuiltIn(), External("github")):
        assert isinstance(decide(FakeTool("t", source, Refused("no")), policy), Reject)
