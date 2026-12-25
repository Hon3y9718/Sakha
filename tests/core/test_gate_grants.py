"""Acceptance tests for the gate's outside-every-grant decision (docs/PLAN.md, ACC 3)."""

from agentos.core.config import PolicyConfig
from agentos.core.gate import Allow, NeedsGrant, PermissionGate, Reject
from agentos.core.models import ToolCall
from agentos.core.tools import Refused, ToolRegistry
from tests.support.tools import FakeTool

CALL = ToolCall("c1", "read_file", {"path": "~/Downloads/x"})


class Probe:
    def __init__(self, answer: NeedsGrant | Exception | None) -> None:
        self._answer = answer
        self.asked: list[ToolCall] = []

    def outside(self, call: ToolCall) -> NeedsGrant | None:
        self.asked.append(call)
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


def decide(tool: FakeTool, probe: Probe | None) -> object:
    registry = ToolRegistry()
    registry.register(tool)
    return PermissionGate(PolicyConfig(), probe).decide(registry, CALL)


def test_acc_3_a_path_outside_every_grant_is_a_decision_with_the_path_and_whether_it_writes() -> (
    None
):
    tool = FakeTool("read_file")
    need = NeedsGrant("/Users/me/Downloads", False)
    assert decide(tool, Probe(need)) == need
    assert (
        tool.assess_calls == 0
    )  # nothing about the call is run or judged before the path is known


def test_acc_3_a_path_that_is_inside_a_grant_is_judged_as_before() -> None:
    probe = Probe(None)
    assert decide(FakeTool("read_file"), probe) == Allow()
    assert probe.asked == [CALL]
    assert isinstance(decide(FakeTool("read_file", assessment=Refused("no")), probe), Reject)


def test_acc_3_without_a_probe_nothing_changes() -> None:
    assert decide(FakeTool("read_file"), None) == Allow()


def test_acc_3_if_the_paths_cannot_be_checked_the_call_is_refused() -> None:
    tool = FakeTool("read_file")
    assert isinstance(decide(tool, Probe(OSError("disk"))), Reject)
    assert tool.assess_calls == 0
