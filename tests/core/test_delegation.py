"""Acceptance tests for the delegation request and its approval (docs/PLAN.md, DELEG 3, 8)."""

import re
import unicodedata
from dataclasses import replace
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.delegation import (
    FORBIDDEN_FLAGS,
    DelegationRequest,
    approval_text,
    branch_for,
    forbidden_in,
)
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId


def _request(
    prompt: str = "fix the build",
    *,
    budget: Decimal | None = Decimal(2),
    title: str = "Claude Code",
) -> DelegationRequest:
    return DelegationRequest(
        agent="claude",
        title=title,
        project="/Users/me/site",
        branch="agentos/abc",
        prompt=prompt,
        hosts=("api.anthropic.com",),
        timeout_secs=1800,
        max_turns=50,
        budget_usd=budget,
    )


def _hidden(text: str) -> list[str]:
    return [
        c
        for c in text
        if c not in "\n\t"
        and (unicodedata.category(c) in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
    ]


# DELEG 3


def test_deleg_3_the_branch_is_named_after_the_task() -> None:
    task = TaskId.new()
    assert branch_for(task) == f"agentos/{task}"


def test_deleg_3_approval_shows_where_what_and_how_far() -> None:
    text = approval_text(_request())
    for shown in (
        "Claude Code",
        "/Users/me/site",
        "agentos/abc",
        "api.anthropic.com",
        "30 minutes",
        "50 turns",
        "$2",
        "fix the build",
    ):
        assert shown in text
    assert "Any other address" in text


def test_deleg_3_an_agent_that_reports_no_cost_says_only_time_and_turns_limit_it() -> None:
    text = approval_text(_request(budget=None))
    assert "reports no cost" in text
    assert "only time and turns" in text
    assert "$" not in text


def test_deleg_3_approval_shows_the_whole_long_prompt() -> None:
    prompt = "\n".join(f"line {n} " + "x" * 200 for n in range(300))
    assert prompt in approval_text(_request(prompt))


def test_deleg_3_approval_writes_out_hiding_characters_in_the_prompt() -> None:
    text = approval_text(_request("ok\x1b[2J\u202egnp.exe\x00 \u200b done"))
    assert _hidden(text) == []
    assert "\\u{001B}" in text
    assert "\\u{202E}" in text


def test_deleg_3_approval_escapes_the_other_outside_fields() -> None:
    request = DelegationRequest(
        agent="codex",
        title="Co\x1bdex",
        project="/p\u202eq",
        branch="agentos/\x07",
        prompt="x",
        hosts=("a\x1b.example",),
        timeout_secs=60,
        max_turns=1,
        budget_usd=None,
    )
    assert _hidden(approval_text(request)) == []


@given(st.lists(st.text(max_size=40), min_size=1, max_size=6))
def test_deleg_3_every_prompt_line_is_shown_and_nothing_hides(lines: list[str]) -> None:
    prompt = "\n".join(lines)
    text = approval_text(_request(prompt))
    assert _hidden(text) == []
    for line in prompt.split("\n"):
        assert escape_for_display(line, keep_layout=True) in text


# DELEG 8

_BAD = [
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
    "--dangerously-bypass-approvals-and-sandbox",
    "--yolo",
    "--full-auto",
    "--approve-for-me",
]


def test_deleg_8_every_wholesale_switch_is_forbidden() -> None:
    assert set(_BAD) <= FORBIDDEN_FLAGS


def test_deleg_8_a_normal_command_line_has_nothing_forbidden() -> None:
    line = ("claude", "-p", "--permission-mode", "dontAsk", "--max-turns", "50", "fix auto bypass")
    assert forbidden_in(line) == ()


def test_deleg_8_bypass_and_auto_permission_modes_are_found_in_both_spellings() -> None:
    assert forbidden_in(("claude", "--permission-mode", "bypassPermissions")) != ()
    assert forbidden_in(("claude", "--permission-mode=auto")) != ()
    assert forbidden_in(("claude", "--permission-mode", "auto")) != ()
    assert forbidden_in(("claude", "--permission-mode", "dontAsk")) == ()


@given(
    flag=st.sampled_from(_BAD),
    before=st.lists(st.sampled_from(["-p", "x", "--max-turns", "5"]), max_size=3),
    after=st.lists(st.sampled_from(["-p", "x", "--max-turns", "5"]), max_size=3),
    value=st.one_of(st.none(), st.text(alphabet="abc/.", min_size=1, max_size=5)),
)
def test_deleg_8_a_forbidden_flag_is_found_wherever_it_is(
    flag: str, before: list[str], after: list[str], value: str | None
) -> None:
    word = flag if value is None else f"{flag}={value}"
    found = forbidden_in((*before, word, *after))
    assert found
    assert re.match(re.escape(flag), found[0])


def test_deleg_8_a_permission_mode_flag_with_no_value_is_not_a_finding() -> None:
    assert forbidden_in(("claude", "--permission-mode")) == ()


def test_deleg_8_the_finding_names_the_forbidden_mode() -> None:
    (found,) = forbidden_in(("claude", "--permission-mode", "bypassPermissions"))
    assert "bypassPermissions" in found


def test_deleg_3_every_host_is_listed() -> None:
    request = replace(_request(), hosts=("api.openai.com", "chatgpt.com"))
    text = approval_text(request)
    assert "api.openai.com, chatgpt.com" in text
