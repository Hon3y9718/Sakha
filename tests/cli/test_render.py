"""Acceptance tests for how agent events are drawn (docs/PLAN.md, CHT 10, 11 and 12)."""

import re
import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.render import Failure, Interrupted, Say, ToolLine, ToolResult, block_for
from agentos.core.approval import ApprovalAnswer
from agentos.core.ids import TaskId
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
    block = block_for(ModelSaid(TASK, "main", 1, "a\nb\\c\x1b[31m‮"))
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
