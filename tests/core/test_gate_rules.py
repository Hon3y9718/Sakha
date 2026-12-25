"""Every gate decision names its rule and a reason, and the audit log records both (DBG-10)."""

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import GateDecision, GateRule, NeedsGrant, PermissionGate
from agentos.core.models import ToolCall
from agentos.core.tools import External, Refused, Risk, Risky, Safe, ToolRegistry
from tests.core.test_agent import call, run_task
from tests.core.test_agent_grants import run
from tests.support.approval import ScriptedApprover
from tests.support.model import ScriptedModel, calls, says
from tests.support.tools import FakeTool


def decide(
    tool: FakeTool,
    policy: PolicyConfig = PolicyConfig(),  # noqa: B008
    *,
    name: str | None = None,
) -> GateDecision:
    registry = ToolRegistry()
    registry.register(tool)
    return PermissionGate(policy).decide(registry, ToolCall("c1", name or tool.name, {}))


def test_dbg_10_each_branch_of_the_gate_names_its_rule() -> None:
    assert decide(FakeTool("a"), name="ghost").rule is GateRule.UNKNOWN_TOOL
    untrusted = FakeTool("a", External("srv"))
    assert decide(untrusted).rule is GateRule.UNTRUSTED_SERVER
    assert decide(FakeTool("a", assessment=RuntimeError("x"))).rule is GateRule.RISK_CHECK_FAILED
    assert decide(FakeTool("a", assessment=Refused("no"))).rule is GateRule.TOOL_REFUSED
    assert decide(FakeTool("a", assessment=Risky("sends"))).rule is GateRule.TOOL_RISKY
    always = PolicyConfig(always_risky=("a",))
    assert decide(FakeTool("a"), always).rule is GateRule.MARKED_RISKY
    allowed = decide(FakeTool("a"))
    assert allowed.rule is GateRule.SAFE_TOOL
    assert allowed.reason == "safe tool"


@given(
    risk=st.one_of(
        st.just(Safe()),
        st.text(st.characters(categories=["L"]), min_size=1).map(Refused),
        st.text(st.characters(categories=["L"]), min_size=1).map(Risky),
        st.just(RuntimeError("boom")),
    ),
    external=st.booleans(),
    trusted=st.booleans(),
    marked=st.booleans(),
    known=st.booleans(),
)
def test_dbg_10_every_decision_has_a_rule_and_a_reason(
    risk: Risk | Exception, external: bool, trusted: bool, marked: bool, known: bool
) -> None:
    tool = FakeTool("t", External("srv") if external else None, assessment=risk)
    policy = PolicyConfig(
        trusted_external=("srv",) if trusted else (), always_risky=("t",) if marked else ()
    )
    decision = decide(tool, policy, name=None if known else "ghost")
    assert decision.rule in set(GateRule)
    assert decision.reason.strip()


def test_dbg_10_audit_events_of_gate_decided_calls_carry_rule_and_reason() -> None:
    tools = (
        FakeTool("safe"),
        FakeTool("risky", assessment=Risky("sends a message")),
        FakeTool("refused", assessment=Refused("not allowed")),
    )
    model = ScriptedModel(
        calls(call("c1", "safe"), call("c2", "risky"), call("c3", "refused"), call("c4", "ghost")),
        says("done"),
    )
    _, _, log = run_task(model, tools, approver=ScriptedApprover(ApprovalAnswer.APPROVED))
    seen = {
        (e.kind, str(e.detail["tool"])): (e.detail.get("rule"), e.detail.get("reason"))
        for e in log.events
        if e.kind in ("tool_called", "approval_requested", "tool_rejected")
    }
    assert seen[("tool_called", "risky")] == ("tool_risky", "sends a message")
    assert seen[("tool_called", "safe")] == ("safe_tool", "safe tool")
    assert seen[("approval_requested", "risky")] == ("tool_risky", "sends a message")
    assert seen[("tool_rejected", "refused")] == ("tool_refused", "not allowed")
    assert seen[("tool_rejected", "ghost")][0] == "unknown_tool"
    assert all(rule and reason for rule, reason in seen.values())


def test_dbg_10_a_call_with_unreadable_arguments_is_rejected_with_its_rule() -> None:
    broken = ToolCall("c1", "safe", {}, bad_arguments=True)
    _, _, log = run_task(ScriptedModel(calls(broken), says("done")), (FakeTool("safe"),))
    (rejected,) = (e for e in log.events if e.kind == "tool_rejected")
    assert rejected.detail["rule"] == "bad_arguments"
    assert rejected.detail["reason"]


def test_dbg_10_the_folder_checks_name_their_rules() -> None:
    class Broken:
        def outside(self, call: ToolCall) -> NeedsGrant | None:
            raise OSError("disk gone")

    class Outside:
        def outside(self, call: ToolCall) -> NeedsGrant | None:
            return NeedsGrant("/elsewhere", False)

    registry = ToolRegistry()
    registry.register(FakeTool("read_file"))
    read = ToolCall("c1", "read_file", {"path": "/elsewhere/a"})
    broken = PermissionGate(PolicyConfig(), Broken()).decide(registry, read)
    assert broken.rule is GateRule.GRANT_CHECK_FAILED
    _, log = run(
        ScriptedModel(calls(read), says("done")),
        registry,
        PermissionGate(PolicyConfig(), Outside()),
    )
    (rejected,) = (e for e in log.events if e.kind == "tool_rejected")
    assert rejected.detail["rule"] == "outside_grants"
