"""Acceptance tests for the AgentOS tools run from chat (docs/PLAN.md, SELF 1, 2, 4, 5; SET 10)."""

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from typing import cast
from uuid import uuid7

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, UserChannel
from agentos.core.audit import Actor
from agentos.core.config import PolicyConfig
from agentos.core.devices import DeviceKind
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import ToolCall
from agentos.core.secrets import Redactor
from agentos.core.task import (
    Channel,
    FromOrder,
    Origin,
    Sender,
    Succeeded,
    Task,
    UserCommand,
)
from agentos.core.time import Timestamp
from agentos.core.tools import (
    CallContext,
    Refused,
    Risk,
    Risky,
    Safe,
    Tool,
    ToolError,
    ToolRegistry,
    call_context,
)
from agentos.tools.agentos import (
    CONSOLE_STOP,
    KEYS_REFUSAL,
    AgentosConfigTool,
    AgentosDevicesTool,
    AgentosDoctorTool,
    AgentosLogsTool,
    AgentosServerTool,
)
from tests.support.approval import ScriptedApprover
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says

CLI = UserCommand(Channel.CLI)
PHONE = UserCommand(Channel.API, Sender("phone", DeviceKind.DEVICE))
ROBOT = UserCommand(Channel.API, Sender("robot", DeviceKind.CLIENT))
ORDER = FromOrder(uuid7(), "nightly")
KEY_VALUE = "sk-live-0123456789abcdef"


class Fakes:
    """What the tools were asked to do, so a test sees that the command ran and with what."""

    def __init__(self) -> None:
        self.done: list[tuple[object, ...]] = []

    def say(self, *what: object) -> str:
        self.done.append(what)
        return f"did {what}"

    def widening(self, name: str, value: str) -> str:
        if name == "shell.read_only":
            raise ToolError("shell.read_only is changed by hand")
        return f"allow {name} {value}"

    def widen(self, actor: Actor, name: str, value: str, decision: ApprovalDecision) -> str:
        return self.say("widen", actor, name, value, decision.answer)


def make() -> tuple[tuple[Tool, ...], Fakes]:
    f = Fakes()
    return (
        AgentosServerTool(
            lambda: "running", lambda: f.say("start"), lambda actor: f.say("stop", actor)
        ),
        AgentosDevicesTool(lambda: "phone", lambda actor, name: f.say("revoke", actor, name)),
        AgentosConfigTool(
            lambda name: f"show {name}",
            lambda name: "10",
            lambda actor, name, value: f.say("set", actor, name, value),
            f.widening,
            f.widen,
        ),
        AgentosDoctorTool(lambda: "no problems found"),
        AgentosLogsTool(lambda limit: f"{limit} lines"),
    ), f


def by_name(name: str) -> tuple[Tool, Fakes]:
    tools, f = make()
    return next(t for t in tools if t.name == name), f


@contextmanager
def running(origin: Origin, agent: str = "main") -> Generator[None]:
    token = call_context.set(CallContext(origin, agent))
    try:
        yield
    finally:
        call_context.reset(token)


def risk(name: str, args: JsonObject, origin: Origin = CLI, agent: str = "main") -> Risk:
    with running(origin, agent):
        return by_name(name)[0].assess(args)


SAFE: list[tuple[str, JsonObject]] = [
    ("agentos_server", {"action": "status"}),
    ("agentos_devices", {"action": "list"}),
    ("agentos_config", {"action": "get"}),
    ("agentos_config", {"action": "get", "name": "model"}),
    ("agentos_doctor", {}),
]
ASKED: list[tuple[str, JsonObject]] = [
    ("agentos_server", {"action": "start"}),
    ("agentos_server", {"action": "stop"}),
    ("agentos_devices", {"action": "revoke", "name": "phone"}),
    ("agentos_config", {"action": "set", "name": "max_steps", "value": "20"}),
    ("agentos_config", {"action": "set", "name": "files.allowed", "value": "/tmp/x"}),
    ("agentos_logs", {}),
    ("agentos_logs", {"limit": 5}),
]


# SELF 1: what is safe and what asks


def test_self_1_reading_actions_are_safe_and_changing_actions_ask() -> None:
    for name, args in SAFE:
        assert risk(name, args) == Safe(), (name, args)
    for name, args in ASKED:
        assert isinstance(risk(name, args), Risky), (name, args)


@given(st.one_of(st.none(), st.text(max_size=12), st.integers()))
def test_self_1_an_unknown_action_is_refused_never_run(action: JsonValue) -> None:
    if action in ("status", "start", "stop"):
        return
    assert isinstance(risk("agentos_server", {"action": action}), Refused)


def test_self_1_only_the_listed_actions_exist_and_none_approves_or_pairs() -> None:
    tools, _ = make()
    actions: dict[str, set[str]] = {}
    for t in tools:
        properties = cast("dict[str, dict[str, list[str]]]", t.input_schema["properties"])
        if "action" in properties:
            actions[t.name] = set(properties["action"]["enum"])
    assert actions == {
        "agentos_server": {"status", "start", "stop"},
        "agentos_devices": {"list", "revoke"},
        "agentos_config": {"get", "set"},
    }
    assert [t.name for t in tools] == [
        "agentos_server",
        "agentos_devices",
        "agentos_config",
        "agentos_doctor",
        "agentos_logs",
    ]


def test_self_1_the_question_names_the_exact_action() -> None:
    with running(CLI):
        device, _ = by_name("agentos_devices")
        assert device.describe({"action": "revoke", "name": "phone"}) == (
            "revoke the paired device phone"
        )
        config, _ = by_name("agentos_config")
        assert config.describe({"action": "set", "name": "max_steps", "value": "20"}) == (
            "change max_steps from 10 to 20"
        )
        assert config.describe({"action": "set", "name": "files.allowed", "value": "/w"}) == (
            "allow files.allowed /w"
        )
        server, _ = by_name("agentos_server")
        assert server.describe({"action": "stop"}) == "stop the AgentOS server"
        logs, _ = by_name("agentos_logs")
        assert logs.describe({"limit": 7}) == "read the last 7 AgentOS log lines"


@given(st.one_of(st.integers(max_value=0), st.integers(min_value=201), st.text(), st.booleans()))
def test_self_1_a_log_limit_outside_the_bound_is_refused(limit: JsonValue) -> None:
    assert isinstance(risk("agentos_logs", {"limit": limit}), Refused)


@pytest.mark.parametrize("limit", [1, 200])
def test_self_1_the_smallest_and_largest_log_limits_are_asked_about_not_refused(
    limit: int,
) -> None:
    assert isinstance(risk("agentos_logs", {"limit": limit}), Risky)


# SELF 4: config from chat


@pytest.mark.parametrize(
    "name", ["secrets", "secrets.openai", "openai_key", "api_token", "PASSWORD", "x.secret"]
)
def test_self_4_keys_are_refused_with_where_to_type_them(name: str) -> None:
    assert risk("agentos_config", {"action": "set", "name": name, "value": KEY_VALUE}) == Refused(
        KEYS_REFUSAL
    )
    assert "agentos keys" in KEYS_REFUSAL
    assert "Settings > Keys" in KEYS_REFUSAL


@pytest.mark.parametrize("name", ["server.listen", "mode"])
def test_self_4_the_listen_address_and_mode_are_console_only(name: str) -> None:
    result = risk("agentos_config", {"action": "set", "name": name, "value": "0.0.0.0"})
    assert isinstance(result, Refused)
    assert "only on the console" in result.reason


def test_self_4_anything_else_is_refused_with_how_to_change_it() -> None:
    for name in ("no.such.setting", "prices", "config_version", "shell.read_only"):
        result = risk("agentos_config", {"action": "set", "name": name, "value": "1"})
        assert isinstance(result, Refused), name
    by_hand = risk("agentos_config", {"action": "set", "name": "prices", "value": "1"})
    assert isinstance(by_hand, Refused)
    assert "by hand" in by_hand.reason


def test_self_4_a_set_without_text_name_and_value_is_refused() -> None:
    assert isinstance(risk("agentos_config", {"action": "set", "name": "max_steps"}), Refused)
    assert isinstance(risk("agentos_config", {"action": "set", "value": "3"}), Refused)
    assert isinstance(
        risk("agentos_config", {"action": "set", "name": "max_steps", "value": 3}), Refused
    )


# SET 10 and SELF 5: who may change things


CHANGES: list[tuple[str, JsonObject]] = [
    ("agentos_server", {"action": "start"}),
    ("agentos_devices", {"action": "revoke", "name": "phone"}),
    ("agentos_config", {"action": "set", "name": "max_steps", "value": "20"}),
    ("agentos_config", {"action": "set", "name": "files.allowed", "value": "/w"}),
]


@pytest.mark.parametrize(
    ("origin", "agent"),
    [
        (ROBOT, "main"),
        (ORDER, "main"),
        (CLI, "helper"),
        (PHONE, "helper"),
        (UserCommand(Channel.API), "main"),
    ],
)
def test_set_10_clients_orders_and_sub_agents_cannot_change_anything(
    origin: Origin, agent: str
) -> None:
    for name, args in CHANGES:
        assert isinstance(risk(name, args, origin, agent), Refused), (name, args)
    assert isinstance(risk("agentos_server", {"action": "stop"}, origin, agent), Refused)
    for name, args in SAFE:
        assert risk(name, args, origin, agent) == Safe()


def test_set_10_a_call_with_no_task_behind_it_cannot_change_anything() -> None:
    tool, _ = by_name("agentos_server")
    assert isinstance(tool.assess({"action": "start"}), Refused)


def test_self_5_stop_from_a_task_that_came_through_the_server_is_refused_not_asked() -> None:
    assert risk("agentos_server", {"action": "stop"}, PHONE) == Refused(CONSOLE_STOP)
    assert "agentos stop" in CONSOLE_STOP
    assert isinstance(risk("agentos_server", {"action": "stop"}, CLI), Risky)
    assert isinstance(risk("agentos_server", {"action": "start"}, PHONE), Risky)


def test_set_10_a_refused_call_does_not_run_even_when_called_directly() -> None:
    tool, f = by_name("agentos_server")
    with running(ROBOT), pytest.raises(ToolError):
        asyncio.run(tool.run({"action": "start"}))
    assert f.done == []


# The tools do what the commands do, through the real agent loop


def loop(
    call: ToolCall,
    origin: Origin = CLI,
    *answers: ApprovalAnswer,
    agent: str = "main",
) -> tuple[str, Fakes, ListAuditLog, ScriptedApprover]:
    tools, f = make()
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    clock = FixedClock(Timestamp(1_766_000_000_000))
    task = Task.new(UserId.local(), origin, "go", clock)
    log = ListAuditLog()
    approver = ScriptedApprover(*answers)
    ctx = AgentContext(approver, log, clock, Redactor([]), agent=agent)  # type: ignore[arg-type]
    model = ScriptedModel(calls(call), says("done"))
    agent_loop = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 5)
    assert asyncio.run(agent_loop.run(task, (), ctx)) == Succeeded("done")
    return str(model.requests[1].messages[-1]), f, log, approver


def kinds(log: ListAuditLog) -> list[str]:
    return [e.kind for e in log.events]


def test_self_1_an_approved_change_runs_once_asked_and_is_audited() -> None:
    call = ToolCall("c1", "agentos_devices", {"action": "revoke", "name": "phone"})
    _, f, log, approver = loop(call, CLI, ApprovalAnswer.APPROVED)
    assert f.done == [("revoke", Actor("user", "chat"), "phone")]
    assert approver.requests[0].summary == "revoke the paired device phone"
    assert {"approval_requested", "tool_called", "tool_returned"} <= set(kinds(log))


def test_self_1_a_denied_change_does_not_run() -> None:
    call = ToolCall("c1", "agentos_server", {"action": "start"})
    _, f, log, _ = loop(call, CLI, ApprovalAnswer.DENIED)
    assert f.done == []
    assert "tool_returned" not in kinds(log)


def test_self_1_a_safe_read_runs_without_asking() -> None:
    _, _, _, approver = loop(ToolCall("c1", "agentos_doctor", {}))
    assert approver.requests == []


def test_set_10_a_client_task_is_rejected_by_the_gate_without_a_question() -> None:
    call = ToolCall("c1", "agentos_config", {"action": "set", "name": "max_steps", "value": "9"})
    _, f, log, approver = loop(call, ROBOT)
    assert f.done == []
    assert approver.requests == []
    assert "tool_rejected" in kinds(log)


def test_set_10_a_sub_agent_cannot_stop_or_change() -> None:
    call = ToolCall("c1", "agentos_devices", {"action": "revoke", "name": "phone"})
    _, f, _, approver = loop(call, CLI, agent="helper")
    assert f.done == []
    assert approver.requests == []


def test_self_4_a_plain_change_is_recorded_for_the_chat_that_asked_and_for_a_phone() -> None:
    call = ToolCall("c1", "agentos_config", {"action": "set", "name": "max_steps", "value": "9"})
    _, f, _, _ = loop(call, CLI, ApprovalAnswer.APPROVED)
    _, g, _, _ = loop(call, PHONE, ApprovalAnswer.APPROVED)
    assert f.done == [("set", Actor("user", "chat"), "max_steps", "9")]
    assert g.done == [("set", Actor("device", "phone"), "max_steps", "9")]


def test_self_4_a_widening_change_is_applied_with_the_users_own_approval() -> None:
    call = ToolCall(
        "c1", "agentos_config", {"action": "set", "name": "files.allowed", "value": "/w"}
    )
    _, f, _, approver = loop(call, CLI, ApprovalAnswer.APPROVED)
    assert f.done == [
        ("widen", Actor("user", "chat"), "files.allowed", "/w", ApprovalAnswer.APPROVED)
    ]
    assert approver.requests[0].summary == "allow files.allowed /w"


def test_self_4_a_widening_change_without_an_approval_is_not_applied() -> None:
    tool, f = by_name("agentos_config")
    with running(CLI), pytest.raises(ToolError):
        asyncio.run(tool.run({"action": "set", "name": "files.allowed", "value": "/w"}))
    assert f.done == []
    decision = ApprovalDecision(ApprovalAnswer.APPROVED, UserId.local(), UserChannel.CLI)
    token = call_context.set(CallContext(CLI, "main", decision))
    try:
        asyncio.run(tool.run({"action": "set", "name": "files.allowed", "value": "/w"}))
    finally:
        call_context.reset(token)
    assert len(f.done) == 1
