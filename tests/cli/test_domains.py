"""Acceptance tests for the addresses a user allowed during a task (docs/PLAN.md, NET 8)."""

import uuid

import pytest

from agentos.cli.domains import approved_domains, offer_pattern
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
