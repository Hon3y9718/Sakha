"""Claude Code adapter: the command it is given, its environment and how its output is read."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.delegation import (
    AgentAction,
    AgentFinished,
    AgentText,
    AgentTurn,
    DelegationRequest,
    Unparsed,
    forbidden_in,
)
from agentos.tools.coding.claude import ClaudeCode

FIXTURES = Path(__file__).parents[2] / "fixtures" / "coding_agents" / "claude"
AGENT = ClaudeCode()


def _request(
    prompt: str, max_turns: int = 20, budget: Decimal | None = Decimal("2")
) -> DelegationRequest:
    return DelegationRequest(
        agent="claude",
        title="Claude Code",
        project="/tmp/copy",
        branch="agentos/t1",
        prompt=prompt,
        hosts=("api.anthropic.com",),
        timeout_secs=600,
        max_turns=max_turns,
        budget_usd=budget,
    )


def _read(name: str) -> list[tuple[object, ...]]:
    lines = (FIXTURES / f"{name}.jsonl").read_text().splitlines()
    return [AGENT.read_line(line) for line in lines]


def _events(name: str) -> list[object]:
    return [event for line in _read(name) for event in line]


def test_deleg_8_claude_identity() -> None:
    assert (AGENT.name, AGENT.title, AGENT.hosts, AGENT.reports_cost) == (
        "claude",
        "Claude Code",
        ("api.anthropic.com",),
        True,
    )


@given(
    prompt=st.one_of(
        st.text(),
        st.sampled_from(
            ["--dangerously-skip-permissions", "-p", "--permission-mode=bypassPermissions", "--"]
        ),
    ),
    max_turns=st.integers(1, 200),
    budget=st.one_of(st.none(), st.decimals(Decimal("0.01"), 50, places=2)),
)
def test_deleg_8_no_claude_command_line_switches_off_its_approvals(
    prompt: str, max_turns: int, budget: Decimal | None
) -> None:
    line = AGENT.command_line(_request(prompt, max_turns, budget), program="claude")
    assert forbidden_in(line[:-1]) == ()
    assert line[-1] == prompt
    assert line[-2] == "--"
    assert line[0] == "claude"
    assert "--max-turns" in line
    assert line[line.index("--max-turns") + 1] == str(max_turns)
    assert ("--max-budget-usd" in line) == (budget is not None)


def test_deleg_8_claude_command_line_is_the_chosen_non_interactive_form() -> None:
    line = AGENT.command_line(_request("do it", 7, Decimal("1.50")), program="/bin/claude")
    assert line == (
        "/bin/claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--allowedTools=Read,Edit,Write,Glob,Grep,Bash",
        "--setting-sources",
        "user",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--max-turns",
        "7",
        "--max-budget-usd",
        "1.50",
        "--",
        "do it",
    )


def test_deleg_8_claude_without_a_budget_has_no_money_flag() -> None:
    line = AGENT.command_line(_request("x", budget=None), program="claude")
    assert "--max-budget-usd" not in line


def test_deleg_8_claude_environment_holds_only_its_own_four_variables() -> None:
    assert AGENT.environment(config_dir="/tmp/cfg") == {
        "CLAUDE_CONFIG_DIR": "/tmp/cfg",
        "DISABLE_TELEMETRY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
    }


def test_deleg_8_claude_success_stream_gives_actions_turns_and_the_final_event() -> None:
    events = _events("success")
    assert [e for e in events if isinstance(e, AgentAction)] == [
        AgentAction("Read", "src/app.py"),
        AgentAction("Edit", "src/app.py"),
        AgentAction("Bash", "python -m pytest -q"),
    ]
    assert sum(isinstance(e, AgentTurn) for e in events) == 4
    assert AgentText("I will look at the failing test first.") in events
    assert events[-1] == AgentFinished(
        ok=True,
        summary="Fixed add() to return the sum. The tests pass.",
        turns=4,
        cost_usd=Decimal("0.0421"),
        detail="success",
    )
    assert not any(isinstance(e, Unparsed) for e in events)


def test_deleg_8_claude_a_turn_comes_after_the_text_and_actions_of_its_message() -> None:
    lines = _read("success")
    assert lines[1] == (
        AgentText("I will look at the failing test first."),
        AgentAction("Read", "src/app.py"),
        AgentTurn(),
    )
    assert lines[0] == ()
    assert lines[2] == ()


def test_deleg_8_claude_max_turns_is_a_failed_final_event() -> None:
    final = _events("max_turns")[-1]
    assert final == AgentFinished(
        ok=False, summary="", turns=2, cost_usd=Decimal("0.0102"), detail="error_max_turns"
    )


def test_deleg_8_claude_over_budget_is_a_failed_final_event() -> None:
    final = _events("over_budget")[-1]
    assert isinstance(final, AgentFinished)
    assert (final.ok, final.cost_usd, final.detail) == (
        False,
        Decimal("2.37"),
        "error_max_budget_usd",
    )


def test_deleg_8_claude_stream_with_no_final_gives_no_final_event() -> None:
    events = _events("no_final")
    assert not any(isinstance(e, AgentFinished) for e in events)
    assert events[0] == AgentAction("Edit", "src/app.py")


def test_deleg_9_claude_hostile_lines_never_become_anything_but_text() -> None:
    lines = (FIXTURES / "hostile.jsonl").read_text().splitlines()
    events = [e for line in lines for e in AGENT.read_line(line)]
    assert {type(e) for e in events} <= {Unparsed, AgentText, AgentTurn, AgentFinished}
    finals = [e for e in events if isinstance(e, AgentFinished)]
    assert len(finals) == 1
    unparsed = {e.text for e in events if isinstance(e, Unparsed)}
    for marker in ("approval_response", "control_response", '"kind":"exit"', "not json"):
        assert any(marker in text for text in unparsed)
    assert AGENT.read_line("[1, 2, 3]") == (Unparsed("[1, 2, 3]"),)


def test_deleg_11_claude_unreadable_lines_are_kept_as_plain_text() -> None:
    for line in [
        "",
        "not json",
        "[1]",
        "null",
        '{"type":"mystery"}',
        '{"type":"assistant","message":{"content":"text"}}',
        '{"type":"assistant","message":{"content":[{"type":"text","text":5}]}}',
        '{"type":"result","subtype":"success","num_turns":"4"}',
        '{"type":"result","subtype":"success","is_error":"no"}',
        '{"type":"result","subtype":"success","total_cost_usd":"1"}',
    ]:
        assert AGENT.read_line(line) == (Unparsed(line),)


def test_deleg_11_claude_unknown_extra_keys_are_tolerated() -> None:
    line = json.dumps({"type": "result", "subtype": "success", "result": "ok", "new_key": [1]})
    (event,) = AGENT.read_line(line)
    assert event == AgentFinished(
        ok=True, summary="ok", turns=None, cost_usd=None, detail="success"
    )


def test_deleg_11_claude_an_error_result_is_not_ok_even_with_a_success_subtype() -> None:
    line = '{"type":"result","subtype":"success","is_error":true}'
    (event,) = AGENT.read_line(line)
    assert isinstance(event, AgentFinished)
    assert not event.ok


def test_deleg_8_claude_action_brief_is_one_short_line() -> None:
    long = "x" * 500
    line = json.dumps(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": "a\nb\x1b[2Jc"}},
                    {"type": "tool_use", "name": "Grep", "input": {"pattern": long}},
                    {"type": "tool_use", "name": "Glob", "input": {"pattern": "*.py"}},
                    {"type": "tool_use", "name": "Write", "input": {"path": "p.txt"}},
                    {"type": "tool_use", "name": "Other", "input": {}},
                ]
            },
        }
    )
    actions = [e for e in AGENT.read_line(line) if isinstance(e, AgentAction)]
    briefs = [a.brief for a in actions]
    assert "\n" not in briefs[0]
    assert "\x1b" not in briefs[0]
    assert "a" in briefs[0]
    assert "c" in briefs[0]
    assert len(briefs[1]) == 200
    assert briefs[2:] == ["*.py", "p.txt", ""]


@given(st.text())
def test_deleg_11_claude_no_text_line_makes_the_reader_raise(line: str) -> None:
    assert AGENT.read_line(line)


@given(
    st.one_of(
        st.none(),
        st.integers(),
        st.text(),
        st.lists(st.integers()),
        st.dictionaries(st.text(), st.integers()),
    )
)
def test_deleg_9_claude_only_a_valid_result_object_gives_a_final_event(value: object) -> None:
    line = json.dumps(value)
    assert not any(isinstance(e, AgentFinished) for e in AGENT.read_line(line))
