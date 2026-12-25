"""Acceptance tests for the task and audit lines (docs/PLAN.md, STA 10, 11 and 13)."""

import unicodedata
import uuid

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.format import audit_lines, clock_text, task_lines
from agentos.core.audit import Actor, AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.task import (
    Cancelled,
    Channel,
    Failed,
    FromOrder,
    Succeeded,
    Task,
    UserCommand,
)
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


# LOG 6: log lines


from agentos.cli.format import log_lines  # noqa: E402
from agentos.store.logs import LogRow  # noqa: E402


def row(**changes: object) -> LogRow:
    values: dict[str, object] = {
        "at": Timestamp(T0),
        "level": "INFO",
        "logger": "agentos.events",
        "event": "model_call",
        "task": "0198-task",
        "user": "local",
        "agent": "main",
        "step": 2,
        "message": "model_call",
        "fields": {"model": "m", "tokens_in": 3},
    }
    values.update(changes)
    return LogRow(**values)  # type: ignore[arg-type]


def test_log_6_a_line_has_time_level_event_task_agent_step_and_the_fields() -> None:
    assert log_lines([row()]) == [
        '2026-12-22 14:03:11  INFO     model_call  0198-task  main  2  {"model":"m","tokens_in":3}'
    ]


def test_log_6_a_record_outside_a_task_shows_dashes_and_a_plain_log_shows_its_message() -> None:
    plain = row(
        event="log",
        level="WARNING",
        task=None,
        agent=None,
        step=None,
        fields={},
        message="the reporter failed: RuntimeError",
    )
    assert log_lines([plain]) == [
        "2026-12-22 14:03:11  WARNING  log  -  -  -  the reporter failed: RuntimeError"
    ]


def test_log_6_no_rows_says_so() -> None:
    assert log_lines([]) == ["no log records"]


def test_log_6_long_fields_are_cut_to_two_hundred_characters_and_marked() -> None:
    (line,) = log_lines([row(fields={"x": "y" * 500})])
    shown = line.split("  2  ", 1)[1]
    assert len(shown) == 201
    assert shown.endswith("\N{HORIZONTAL ELLIPSIS}")


def test_log_6_hiding_characters_and_line_breaks_in_any_part_are_written_out() -> None:
    hostile = row(
        event="x\x1b[31m",
        agent="a" + chr(0x202E) + "b",
        message="two\nlines" + chr(0x200B),
        fields={},
    )
    plain = row(event="log", fields={}, message="one\ntwo" + chr(0x202E))
    for line in log_lines([hostile, plain]):
        assert "\n" not in line
        assert "\x1b" not in line
        assert chr(0x202E) not in line
        assert chr(0x200B) not in line
    assert "\\u{001B}" in log_lines([hostile])[0]
    assert log_lines([plain])[0].endswith("one\\ntwo\\u{202E}")


def test_log_6_fields_are_shown_in_name_order_and_accents_are_kept() -> None:
    (line,) = log_lines([row(fields={"zebra": 1, "alpha": "caf\u00e9"})])
    assert line.endswith('{"alpha":"caf\u00e9","zebra":1}')


def test_sched_6_a_task_from_an_order_shows_the_order_and_its_name_written_out() -> None:
    clock = FixedClock(Timestamp(T0))
    plain = Task.new(UserId.local(), FromOrder(uuid.uuid7(), "morning"), "summarise", clock)
    sneaky = Task.new(UserId.local(), FromOrder(uuid.uuid7(), "a\u202eb"), "summarise", clock)
    assert task_lines([plain]) == [
        f"{plain.id}  2026-12-22 14:03:11  running  order morning  summarise"
    ]
    assert "a\\u{202E}b" in task_lines([sneaky])[0]
    assert "\u202e" not in task_lines([sneaky])[0]
