"""Pairing from chat: the code goes to the user only (docs/PLAN.md, SELF 3)."""

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from uuid import uuid7

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.audit import Actor
from agentos.core.config import PolicyConfig
from agentos.core.devices import DeviceKind, DeviceNameError
from agentos.core.gate import NeedsApproval, PermissionGate
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, FromOrder, Origin, Sender, Succeeded, Task, UserCommand
from agentos.core.time import Timestamp
from agentos.core.tools import (
    CallContext,
    Refused,
    Risky,
    ToolError,
    ToolRegistry,
    call_context,
    user_display,
)
from agentos.tools.agentos import AgentosPairTool
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says

CLI = UserCommand(Channel.CLI)
PHONE = UserCommand(Channel.API, Sender("phone", DeviceKind.DEVICE))
ROBOT = UserCommand(Channel.API, Sender("robot", DeviceKind.CLIENT))
ORDER = FromOrder(uuid7(), "nightly")
ARGS: JsonObject = {"name": "tablet", "kind": "device"}


class Pairs:
    def __init__(self, code: str = "K7Q2-M9XD-41") -> None:
        self.code = code
        self.made: list[tuple[Actor, str, DeviceKind]] = []

    def __call__(self, actor: Actor, name: str, kind: DeviceKind) -> tuple[str, ...]:
        self.made.append((actor, name, kind))
        return (f"pairing code for {name}: {self.code}", "it works once")


@contextmanager
def running(origin: Origin, shown: list[str] | None, agent: str = "main") -> Generator[None]:
    context = call_context.set(CallContext(origin, agent))
    display = user_display.set(shown.append if shown is not None else None)
    try:
        yield
    finally:
        user_display.reset(display)
        call_context.reset(context)


def test_self_3_pairing_asks_every_time_and_names_the_kind_and_name() -> None:
    tool = AgentosPairTool(Pairs())
    with running(CLI, []):
        assert isinstance(tool.assess(ARGS), Risky)
        assert tool.describe({"name": "tablet", "kind": "client"}) == (
            "pair a new client named tablet"
        )


@pytest.mark.parametrize("origin", [ROBOT, ORDER])
def test_self_3_clients_and_standing_orders_cannot_pair(origin: Origin) -> None:
    pairs = Pairs()
    tool = AgentosPairTool(pairs)
    with running(origin, []):
        assert isinstance(tool.assess(ARGS), Refused)
        with pytest.raises(ToolError):
            asyncio.run(tool.run(ARGS))
    assert pairs.made == []


def test_self_3_a_sub_agent_cannot_pair() -> None:
    tool = AgentosPairTool(Pairs())
    with running(CLI, [], agent="helper"):
        assert isinstance(tool.assess(ARGS), Refused)


def test_self_3_without_a_private_place_to_show_the_code_nothing_is_made() -> None:
    pairs = Pairs()
    tool = AgentosPairTool(pairs)
    with running(PHONE, None):
        refused = tool.assess(ARGS)
        assert isinstance(refused, Refused)
        assert "agentos devices add" in refused.reason
        with pytest.raises(ToolError):
            asyncio.run(tool.run(ARGS))
    assert pairs.made == []


@pytest.mark.parametrize(
    "args", [{"name": "x"}, {"name": 5, "kind": "device"}, {"name": "x", "kind": "root"}]
)
def test_self_3_a_call_without_a_text_name_and_a_known_kind_is_refused(
    args: dict[str, object],
) -> None:
    with running(CLI, []):
        assert isinstance(AgentosPairTool(Pairs()).assess(args), Refused)  # type: ignore[arg-type]


def loop(code: str, *answers: ApprovalAnswer) -> tuple[str, list[str], ListAuditLog, Pairs]:
    pairs = Pairs(code)
    registry = ToolRegistry()
    registry.register(AgentosPairTool(pairs))
    clock = FixedClock(Timestamp(1_766_000_000_000))
    task = Task.new(UserId.local(), CLI, "pair my tablet", clock)
    log = ListAuditLog()
    ctx = AgentContext(ScriptedApprover(*answers), log, clock, Redactor([]))  # type: ignore[arg-type]
    model = ScriptedModel(calls(ToolCall("c1", "agentos_pair", ARGS)), says("done"))
    agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 5)
    shown: list[str] = []
    display = user_display.set(shown.append)
    try:
        assert asyncio.run(agent.run(task, (), ctx)) == Succeeded("done")
    finally:
        user_display.reset(display)
    seen = "\n".join(str(r.messages) for r in model.requests)
    return seen, shown, log, pairs


def test_self_3_an_approved_pairing_shows_the_code_to_the_user_only() -> None:
    seen, shown, log, pairs = loop("K7Q2-M9XD-41", ApprovalAnswer.APPROVED)
    assert any("K7Q2-M9XD-41" in line for line in shown)
    assert "K7Q2-M9XD-41" not in seen
    assert "shown to the user" in seen
    assert pairs.made == [(Actor("user", "chat"), "tablet", DeviceKind.DEVICE)]
    assert {"tool_called", "tool_returned"} <= {e.kind for e in log.events}


def test_self_3_a_denied_pairing_makes_and_shows_nothing() -> None:
    _, shown, _, pairs = loop("K7Q2-M9XD-41", ApprovalAnswer.DENIED)
    assert shown == []
    assert pairs.made == []


@given(st.text(alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ23456789-", min_size=10, max_size=24))
def test_self_3_a_code_is_in_the_shown_text_and_in_nothing_the_model_or_the_records_hold(
    code: str,
) -> None:
    seen, shown, log, _ = loop(code, ApprovalAnswer.APPROVED)
    assert any(code in line for line in shown)
    records = "\n".join(f"{e.kind} {e.detail} {e.actor}" for e in log.events)
    assert code not in seen
    assert code not in records


def test_self_3_the_pairing_is_always_asked_even_when_the_tool_is_trusted_or_marked() -> None:
    registry = ToolRegistry()
    registry.register(AgentosPairTool(Pairs()))
    policy = PolicyConfig(trusted_external=("agentos_pair",), always_risky=())
    with running(CLI, []):
        decision = PermissionGate(policy).decide(registry, ToolCall("c1", "agentos_pair", ARGS))
    assert isinstance(decision, NeedsApproval)


def test_self_3_what_the_user_is_asked_has_control_characters_escaped() -> None:
    tool = AgentosPairTool(Pairs())
    text = tool.describe({"name": "tab\x1b[31m\nlet", "kind": "device"})
    assert "\x1b" not in text
    assert "\n" not in text
    assert text.startswith("pair a new device named tab")


def test_self_3_each_refusal_says_who_may_not_pair() -> None:
    tool = AgentosPairTool(Pairs())
    reasons: dict[str, str] = {}
    for label, origin, agent in (
        ("client", ROBOT, "main"),
        ("order", ORDER, "main"),
        ("sub", CLI, "helper"),
    ):
        with running(origin, [], agent=agent):
            refused = tool.assess(ARGS)
            assert isinstance(refused, Refused)
            reasons[label] = refused.reason
    assert "client" in reasons["client"]
    assert "standing order" in reasons["order"]
    assert "sub-agent" in reasons["sub"]


def test_self_3_a_phone_pairs_as_that_device_with_the_asked_kind_and_name() -> None:
    pairs = Pairs()
    shown: list[str] = []
    with running(PHONE, shown):
        asyncio.run(AgentosPairTool(pairs).run({"name": "bot", "kind": "client"}))
    assert pairs.made == [(Actor("device", "phone"), "bot", DeviceKind.CLIENT)]
    assert shown == ["pairing code for bot: K7Q2-M9XD-41", "it works once"]


def test_self_3_a_name_the_store_refuses_is_an_error_and_shows_nothing() -> None:
    def refuse(_actor: Actor, _name: str, _kind: DeviceKind) -> tuple[str, ...]:
        raise DeviceNameError("that name is not allowed")

    shown: list[str] = []
    with running(CLI, shown), pytest.raises(ToolError, match="that name is not allowed"):
        asyncio.run(AgentosPairTool(refuse).run(ARGS))
    assert shown == []


def test_self_3_the_result_the_model_gets_names_the_device_and_not_the_code() -> None:
    with running(CLI, []):
        out = asyncio.run(AgentosPairTool(Pairs("ZZ99-ZZ99-99")).run(ARGS))
    assert "tablet" in out.for_model
    assert "ZZ99" not in out.for_model
    assert "ZZ99" not in out.for_audit
