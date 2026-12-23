"""Acceptance tests for the shell lines a user approved during a task (docs/PLAN.md, ASK 5, 7)."""

from agentos.cli.trust import approved_shell_lines
from agentos.core.audit import AuditEvent
from agentos.core.jsonvalue import JsonObject
from tests.cli.test_domains import APPROVED, DENIED, asked, event


def shell_asked() -> AuditEvent:
    return event("approval_requested", {"tool": "shell", "summary": "run", "reason": "tier 1"})


def call(command: str | int, *, tier: str = "1", rule: bool = False) -> list[AuditEvent]:
    """The records of one approved shell call, as the agent writes them."""
    returned: JsonObject = {"tool": "shell", "output": "exit code 0", "tier": tier}
    if rule:
        returned["rule"] = "trusted"
    return [
        shell_asked(),
        APPROVED,
        event("tool_called", {"tool": "shell", "args": {"command": command}}),
        event("tool_returned", returned),
    ]


def test_ask_5_an_approved_tier_1_line_that_ran_with_no_saved_rule_is_offered_once() -> None:
    events = [*call("pytest -q"), *call("make"), *call("pytest -q")]
    assert approved_shell_lines(events) == ["pytest -q", "make"]


def test_ask_7_only_tier_1_lines_are_offered_whatever_the_user_answered() -> None:
    events = [
        *call("ls", tier="0"),
        *call("curl x", tier="2"),
        *call("rm y", tier="3"),
        *call("pytest > out", tier="unclear"),
        *call("make", rule=True),
    ]
    assert approved_shell_lines(events) == []


def test_ask_5_a_denied_line_and_a_call_that_failed_are_never_offered() -> None:
    failed = event("tool_returned", {"tool": "shell", "output": "sandbox failed"}, "error")
    events = [shell_asked(), DENIED, shell_asked(), APPROVED, *call("make")[2:3], failed]
    assert approved_shell_lines(events) == []


def test_ask_5_an_address_question_inside_a_run_is_not_taken_for_the_command_question() -> None:
    first, *rest = call("pytest")
    asked_inside = [asked("blocked.example"), DENIED]
    assert approved_shell_lines([first, rest[0], rest[1], *asked_inside, rest[2]]) == ["pytest"]


def test_ask_5_records_of_other_tools_and_a_command_that_is_not_text_are_ignored() -> None:
    other = event("tool_returned", {"tool": "write_file", "tier": "1"})
    assert approved_shell_lines([*call("make")[:3], other, *call(7)]) == []


def test_ask_5_a_call_that_ran_without_any_question_is_not_offered() -> None:
    ran_unasked = call("make")[2:]
    assert approved_shell_lines(ran_unasked) == []
    assert approved_shell_lines([*call("pytest"), *ran_unasked]) == ["pytest"]
    assert approved_shell_lines([*call("pytest"), ran_unasked[1]]) == ["pytest"]
    assert approved_shell_lines(ran_unasked[1:]) == []
