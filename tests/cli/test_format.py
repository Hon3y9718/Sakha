"""Acceptance tests for the task and audit lines (docs/PLAN.md, STA 10, 11 and 13)."""

import unicodedata
import uuid

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.format import audit_lines, clock_text, task_lines
from agentos.core.audit import Actor, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.task import Cancelled, Channel, Failed, Succeeded, Task, UserCommand
from agentos.core.time import Timestamp
from tests.support.clock import FixedClock

# 2026-12-22 14:03:11 UTC
T0 = 1_797_948_191_000
HIDING = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}


def make_task(text: str = "list the files", at: int = T0) -> Task:
    return Task.new(UserId.local(), UserCommand(Channel.CLI), text, FixedClock(Timestamp(at)))


def make_event(kind: str = "tool_called", detail: dict[str, object] | None = None) -> AuditEvent:
    return AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(T0),
        user=UserId.local(),
        task=TaskId.new(),
        actor=Actor("agent", "tool-loop"),
        kind=kind,
        outcome="ok",
        detail=detail or {},  # type: ignore[arg-type]
    )


def test_sta_10_a_moment_is_shown_as_utc_date_and_time() -> None:
    assert clock_text(Timestamp(T0)) == "2026-12-22 14:03:11"
    assert clock_text(Timestamp(0)) == "1970-01-01 00:00:00"


def test_sta_10_a_task_line_has_id_time_status_and_the_start_of_the_request() -> None:
    task = make_task()
    assert task_lines([task]) == [f"{task.id}  2026-12-22 14:03:11  running  list the files"]


def test_sta_10_each_status_has_its_word() -> None:
    clock = FixedClock(Timestamp(T0 + 1000))
    words = [
        make_task().finish(status, clock) for status in (Succeeded("x"), Failed("why"), Cancelled())
    ]
    assert [line.split("  ")[2] for line in task_lines(words)] == [
        "succeeded",
        "failed",
        "cancelled",
    ]


def test_sta_10_a_long_request_is_cut_to_sixty_characters_and_marked() -> None:
    (line,) = task_lines([make_task("x" * 100)])
    assert line.endswith("  " + "x" * 60 + "\N{HORIZONTAL ELLIPSIS}")
    (line,) = task_lines([make_task("y" * 60)])
    assert line.endswith("  " + "y" * 60)


def test_sta_10_there_are_lines_in_the_order_given_and_none_means_no_tasks_yet() -> None:
    first, second = make_task("first"), make_task("second", T0 + 5000)
    lines = task_lines([second, first])
    assert [line.rsplit("  ", 1)[1] for line in lines] == ["second", "first"]
    assert task_lines([]) == ["no tasks yet"]


def test_sta_13_a_request_with_hiding_characters_is_shown_written_out_on_one_line() -> None:
    (line,) = task_lines([make_task("ls\nrm -rf ~ " + chr(0x202E) + " \x1b[31m")])
    assert line.endswith("  ls\\nrm -rf ~ \\u{202E} \\u{001B}[31m")
    assert "\n" not in line


def test_sta_11_an_audit_line_has_time_actor_kind_outcome_and_the_detail() -> None:
    event = make_event("tool_called", {"tool": "read_file", "args": {"path": "a.txt"}})
    (line,) = audit_lines([event])
    assert line == (
        "2026-12-22 14:03:11  agent:tool-loop  tool_called  ok  "
        '{"args":{"path":"a.txt"},"tool":"read_file"}'
    )


def test_sta_11_an_event_with_no_detail_has_no_trailing_text() -> None:
    (line,) = audit_lines([make_event("task_started", {})])
    assert line == "2026-12-22 14:03:11  agent:tool-loop  task_started  ok"


def test_sta_11_a_long_detail_is_cut_to_200_characters_and_marked() -> None:
    (line,) = audit_lines([make_event(detail={"output": "z" * 500})])
    detail = line.split("  ok  ", 1)[1]
    assert len(detail) == 201
    assert detail.endswith("\N{HORIZONTAL ELLIPSIS}")


def test_sta_11_accents_are_kept_and_hiding_characters_in_the_detail_are_written_out() -> None:
    (line,) = audit_lines([make_event(detail={"text": "café " + chr(0x202E) + "x"})])
    assert "café" in line
    assert "\\u{202E}" in line


ANY = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=300)


@given(ANY, ANY)
def test_sta_13_no_line_ever_holds_a_hiding_character_or_a_line_break(
    text: str, detail: str
) -> None:
    lines = [
        *task_lines([make_task(text if text.strip() else "x")]),
        *audit_lines([make_event(detail={"d": detail})]),
    ]
    for line in lines:
        assert "\n" not in line
        for char in line:
            assert unicodedata.category(char) not in HIDING
            assert unicodedata.category(char) != "Zs" or char == " "
