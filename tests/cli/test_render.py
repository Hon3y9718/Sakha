"""Acceptance tests for how agent events are drawn (docs/PLAN.md, CHT 10, 11 and 12)."""

import re
import unicodedata
import uuid

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.render import (
    Failure,
    Interrupted,
    Say,
    ToolLine,
    ToolResult,
    block_for,
    transcript_lines,
)
from agentos.core.approval import ApprovalAnswer
from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonValue
from agentos.core.reporter import (
    AgentEvent,
    ApprovalAnswered,
    ApprovalAsked,
    ModelCalled,
    ModelSaid,
    TaskFinished,
    TaskStarted,
    ToolFinished,
    ToolStarted,
)
from agentos.core.task import Cancelled, Failed, Succeeded
from agentos.core.time import Timestamp

TASK = TaskId.new()
HIDING = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
ANY = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=120)


def hides(text: str, allowed: str = "") -> bool:
    return any(
        char not in allowed
        and (
            unicodedata.category(char) in HIDING
            or (unicodedata.category(char) == "Zs" and char != " ")
        )
        for char in text
    )


# CHT 10: which events draw something


def test_cht_10_the_models_text_is_a_reply_block() -> None:
    assert block_for(ModelSaid(TASK, "main", 1, "Hello\nthere")) == Say("Hello\nthere")


def test_cht_10_a_tool_call_is_a_line_with_its_name_and_summary() -> None:
    assert block_for(ToolStarted(TASK, "main", 1, "c1", "read_file", "a.txt")) == ToolLine(
        "read_file", "a.txt"
    )


def test_cht_10_a_finished_call_is_a_result_line_marked_by_how_it_went() -> None:
    assert block_for(ToolFinished(TASK, "main", 1, "c1", "read_file", True, "12 bytes")) == (
        ToolResult("12 bytes", True)
    )
    assert block_for(ToolFinished(TASK, "main", 1, "c1", "read_file", False, "denied")) == (
        ToolResult("denied", False)
    )


def test_cht_10_a_failed_task_shows_why_and_a_cancelled_one_says_interrupted() -> None:
    assert block_for(TaskFinished(TASK, "main", 2, Failed("model call failed: rate_limited"))) == (
        Failure("model call failed: rate_limited")
    )
    assert block_for(TaskFinished(TASK, "main", 2, Cancelled())) == Interrupted()


def test_cht_10_these_events_draw_nothing() -> None:
    quiet: list[AgentEvent] = [
        TaskStarted(TASK, "main", 0, "hi"),
        ModelCalled(TASK, "main", 1, 10, 5),
        ApprovalAsked(TASK, "main", 1, "c1", "shell", "ls", "needs approval"),
        ApprovalAnswered(TASK, "main", 1, "c1", ApprovalAnswer.DENIED, "no thanks"),
        TaskFinished(TASK, "main", 2, Succeeded("done")),
    ]
    assert [block_for(event) for event in quiet] == [None] * 5


# CHT 11: everything drawn is made safe


def test_cht_11_a_reply_keeps_its_layout_and_writes_out_what_could_hide_something() -> None:
    block = block_for(ModelSaid(TASK, "main", 1, "a\nb\\c\x1b[31m\u202e"))
    assert block == Say("a\nb\\c\\u{001B}[31m\\u{202E}")


def test_cht_11_tool_lines_and_results_are_one_line_with_line_breaks_written_out() -> None:
    line = block_for(ToolStarted(TASK, "main", 1, "c1", "sh\nell", "ls\nrm -rf ~"))
    assert line == ToolLine("sh\\nell", "ls\\nrm -rf ~")
    result = block_for(ToolFinished(TASK, "main", 1, "c1", "t", True, "a\r\nb"))
    assert result == ToolResult("a\\r\\nb", True)
    failure = block_for(TaskFinished(TASK, "main", 1, Failed("x\ny")))
    assert failure == Failure("x\\ny")


@given(ANY, ANY, ANY)
def test_cht_11_no_block_ever_holds_a_hiding_character_or_a_line_break_where_it_must_not(
    one: str, two: str, three: str
) -> None:
    say = block_for(ModelSaid(TASK, "main", 1, one))
    assert isinstance(say, Say)
    assert not hides(say.text, allowed="\n\t")
    line = block_for(ToolStarted(TASK, "main", 1, "c", one, two))
    assert isinstance(line, ToolLine)
    result = block_for(ToolFinished(TASK, "main", 1, "c", one, True, three))
    assert isinstance(result, ToolResult)
    failure = block_for(TaskFinished(TASK, "main", 1, Failed(three)))
    assert isinstance(failure, Failure)
    for text in (line.name, line.summary, result.brief, failure.reason):
        assert not hides(text)
        assert "\n" not in text
        assert "\t" not in text


# APP 4: a markdown link shows where it goes


def test_app_4_a_link_is_drawn_as_its_text_followed_by_its_address() -> None:
    block = block_for(ModelSaid(TASK, "main", 1, "see [the docs](https://example.com/a?b=c) now"))
    assert block == Say("see the docs (https://example.com/a?b=c) now")


def test_app_4_every_link_shows_its_address_even_when_one_link_is_inside_another() -> None:
    text = "[a](http://x.y/z) and [[b](http://q.r)](http://s.t)"
    assert block_for(ModelSaid(TASK, "main", 1, text)) == Say(
        "a (http://x.y/z) and b (http://q.r) (http://s.t)"
    )


@given(ANY)
def test_app_4_no_link_is_left_for_the_markdown_widget_to_hide_the_address_of(text: str) -> None:
    block = block_for(ModelSaid(TASK, "main", 1, text))
    assert isinstance(block, Say)
    assert not re.search(r"\[[^\]]*\]\([^)\s]*\)", block.text)


# CHAT 32: the full transcript from the audit events


def audit(kind: str, outcome: Outcome = "ok", **detail: JsonValue) -> AuditEvent:
    return AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(0),
        user=UserId.local(),
        task=TASK,
        actor=Actor("agent", "main"),
        kind=kind,
        outcome=outcome,
        detail=detail,
    )


def test_chat_32_each_tool_call_shows_its_full_input_and_every_line_of_its_output() -> None:
    long_path = "dir/" + "x" * 500
    lines = transcript_lines(
        [
            audit("tool_called", tool="read_file", args={"path": long_path}),
            audit("tool_returned", tool="read_file", output="first\nsecond\n\tthird"),
        ]
    )
    text = "\n".join(lines)
    assert long_path in text
    for part in ("read_file", "first", "second", "\tthird"):
        assert part in text
    assert any(line.strip() == "second" for line in lines)


def test_chat_32_a_call_reads_as_the_tool_then_labelled_input_and_output_in_order() -> None:
    lines = transcript_lines(
        [
            audit("tool_called", tool="a", args={"b": 1, "a": "é"}),
            audit("tool_returned", tool="a", output="x\ny"),
            audit("tool_called", tool="c", args={}),
            audit("tool_returned", "error", tool="c", output="bad"),
            audit("tool_rejected", tool="d", reason="no"),
        ]
    )
    assert lines == [
        "> a",
        "  input:",
        '    {"a": "é", "b": 1}',
        "  output:",
        "    x",
        "    y",
        "> c",
        "  input:",
        "    {}",
        "  failed:",
        "    bad",
        "> d",
        "  refused:",
        "    no",
    ]


def test_chat_32_a_missing_tool_name_or_output_shows_as_empty() -> None:
    assert transcript_lines([audit("tool_called", args={}), audit("tool_returned")]) == [
        "> ",
        "  input:",
        "    {}",
        "  output:",
        "    ",
    ]


def test_chat_32_a_failed_or_refused_call_shows_why() -> None:
    lines = transcript_lines(
        [
            audit("tool_returned", "error", tool="shell", error="OSError"),
            audit("tool_rejected", tool="shell", reason="not allowed here"),
        ]
    )
    text = "\n".join(lines)
    assert "failed:" in text
    assert "OSError" in text
    assert "not allowed here" in text


def test_chat_32_events_that_are_not_tool_calls_add_nothing() -> None:
    assert transcript_lines([audit("task_started", input="hello")]) == []


def test_chat_32_hiding_characters_are_written_out_but_lines_stay_lines() -> None:
    lines = transcript_lines(
        [
            audit("tool_called", tool="t\u202e", args={"q": "a\u200bb"}),
            audit("tool_returned", tool="t", output="one\u202etwo\nthree"),
        ]
    )
    text = "\n".join(lines)
    assert "\\u{202E}" in text
    assert "\\u{200B}" in text
    assert any(line.strip() == "three" for line in lines)


@given(ANY, ANY, ANY)
def test_chat_32_no_line_holds_a_hiding_character_for_any_input(
    tool: str, argument: str, output: str
) -> None:
    lines = transcript_lines(
        [
            audit("tool_called", tool=tool, args={argument: argument}),
            audit("tool_returned", tool=tool, output=output),
            audit("tool_rejected", tool=tool, reason=output),
        ]
    )
    for line in lines:
        assert not hides(line, allowed="\t")
