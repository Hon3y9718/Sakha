"""Acceptance tests for the addresses a user allowed during a task (docs/PLAN.md, NET 8)."""

import uuid
from dataclasses import replace

import pytest

from agentos.cli.domains import approved_connector_hosts, approved_domains, offer_pattern
from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Timestamp

TASK = TaskId.new()


def event(kind: str, detail: JsonObject | None = None, outcome: Outcome = "ok") -> AuditEvent:
    return AuditEvent(
        uuid.uuid7(),
        Timestamp(1),
        UserId.local(),
        TASK,
        Actor("agent", "tool-loop"),
        kind,
        outcome,
        detail or {},
    )


def asked(host: str, port: int | None = 443) -> AuditEvent:
    detail: JsonObject = {"tool": "shell", "summary": "x", "reason": "y", "host": host}
    if port is not None:
        detail["port"] = port
    return event("approval_requested", detail)


APPROVED = event("approval_answered", {"answer": "approved"})
DENIED = event("approval_answered", {"answer": "denied"}, "denied")


def test_net_8_an_approved_question_gives_its_address_and_a_denied_one_gives_nothing() -> None:
    events = [asked("a.example"), APPROVED, asked("b.example", 8080), DENIED]
    assert approved_domains(events) == [("a.example", 443)]


def test_net_8_an_address_with_no_port_has_none() -> None:
    assert approved_domains([asked("a.example", None), APPROVED]) == [("a.example", None)]


def test_net_8_each_address_comes_once_in_the_order_it_was_first_approved() -> None:
    events = [
        asked("b.example"),
        APPROVED,
        asked("a.example"),
        APPROVED,
        asked("b.example"),
        APPROVED,
    ]
    assert approved_domains(events) == [("b.example", 443), ("a.example", 443)]


def test_net_8_the_approval_of_a_tool_is_never_mistaken_for_an_address() -> None:
    tool_question = event(
        "approval_requested", {"tool": "shell", "summary": "run ls", "reason": "shell"}
    )
    events = [tool_question, APPROVED, asked("a.example"), DENIED, event("tool_returned")]
    assert approved_domains(events) == []


def test_net_8_an_answer_with_no_question_before_it_and_odd_details_are_ignored() -> None:
    odd = event("approval_requested", {"host": 42, "port": "x"})
    assert approved_domains([APPROVED, odd, APPROVED, event("task_finished")]) == []
    assert approved_domains([]) == []


@pytest.mark.parametrize(
    ("host", "port", "offered"),
    [
        ("api.example.com", 443, "api.example.com:443"),
        ("API.Example.com", None, "api.example.com"),
        ("8.8.8.8", 53, "8.8.8.8:53"),
        ("localhost", 3000, None),
        ("127.0.0.1", 8080, None),
        ("192.168.1.5", None, None),
        ("169.254.169.254", 80, None),
        ("::1", 80, None),
    ],
)
def test_net_8_only_addresses_that_are_not_on_your_own_network_are_offered_as_they_were(
    host: str, port: int | None, offered: str | None
) -> None:
    assert offer_pattern(host, port) == offered


def test_net_8_a_second_answer_with_no_new_question_adds_nothing() -> None:
    assert approved_domains([asked("a.example"), APPROVED, APPROVED, APPROVED]) == [
        ("a.example", 443)
    ]


# KH 1: the addresses a connector was allowed during a task


def connector_asked(
    connector: str, host: str, port: int | None, *, allowed: bool = True, at: int = 5_000
) -> AuditEvent:
    detail: JsonObject = {"connector": connector, "host": host, "port": port, "allowed": allowed}
    made = event("connector_host_asked", detail, "ok" if allowed else "denied")
    return replace(made, at=Timestamp(at))


def test_kh_1_only_addresses_the_user_allowed_since_the_task_began_come_back_once_each() -> None:
    events = [
        connector_asked("notes", "old.example", 443, at=100),
        connector_asked("notes", "b.example", 443),
        connector_asked("notes", "no.example", 443, allowed=False),
        event("approval_answered", {"answer": "approved"}),
        connector_asked("other", "a.example", None),
        connector_asked("notes", "b.example", 443, at=6_000),
    ]
    assert approved_connector_hosts(events, Timestamp(5_000)) == [
        ("notes", "b.example", 443),
        ("other", "a.example", None),
    ]


def test_kh_1_a_record_with_odd_details_is_ignored() -> None:
    odd = event("connector_host_asked", {"connector": 1, "host": "a.example", "allowed": True})
    odd2 = event("connector_host_asked", {"connector": "n", "host": 2, "allowed": True})
    odd3 = event(
        "connector_host_asked", {"connector": "n", "host": "a", "port": "x", "allowed": True}
    )
    assert approved_connector_hosts([odd, odd2, odd3], Timestamp(0)) == []
