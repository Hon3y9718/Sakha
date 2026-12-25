"""Acceptance tests for the debug timeline, events file and redacted config (docs/PLAN.md, DBG)."""

import datetime
import json
import string
import tomllib
import uuid

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.debug import (
    DebugLevel,
    LogLine,
    TaskTrace,
    events_jsonl,
    redacted_config,
    timeline_markdown,
)
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor, Secret
from agentos.core.time import Timestamp

TASK = TaskId(uuid.uuid7())
NO_SECRETS = Redactor([])


def ev(
    kind: str,
    detail: JsonObject,
    *,
    at: int = 1_000,
    outcome: Outcome = "ok",
    actor: Actor | None = None,
) -> AuditEvent:
    return AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(at),
        user=UserId.local(),
        task=TASK,
        actor=actor or Actor("agent", "main"),
        kind=kind,
        outcome=outcome,
        detail=detail,
    )


def log(
    event: str,
    *,
    at: int = 1_000,
    level: str = "INFO",
    message: str = "",
    fields: JsonObject | None = None,
) -> LogLine:
    return LogLine(
        at=Timestamp(at),
        level=level,
        logger="agentos.core.agent",
        event=event,
        task=str(TASK),
        step=1,
        message=message,
        fields=fields or {},
    )


def timeline(
    events: list[AuditEvent],
    logs: list[LogLine] | None = None,
    level: DebugLevel = DebugLevel.FULL,
    redactor: Redactor = NO_SECRETS,
) -> str:
    return timeline_markdown([TaskTrace(TASK, events, logs or [])], level, redactor)


RUN = [
    ev("task_started", {"input": "send the budget email to bob"}, at=1_000),
    ev(
        "model_call",
        {"model": "openai/gpt-5", "tokens_in": 120, "tokens_out": 33, "latency_ms": 840},
        at=2_000,
    ),
    ev(
        "tool_called",
        {
            "tool": "send_email",
            "args": {"to": "bob@example.com", "body": "the budget is 12000"},
            "rule": "risky_action",
            "reason": "sending email is risky",
        },
        at=3_000,
    ),
    ev("tool_returned", {"tool": "send_email", "output": "sent to bob: ok"}, at=4_000),
    ev("task_finished", {"status": "succeeded"}, at=5_000),
]


# DBG 2


def test_dbg_2_the_timeline_lists_every_audit_event_in_order() -> None:
    text = timeline(RUN)
    positions = [
        text.index(marker)
        for marker in ("Request", "Model call", "send_email", "returned", "Task succeeded")
    ]
    assert positions == sorted(positions)
    assert text.count("\n1. ") == 1
    assert "\n5. " in text
    assert "\n6. " not in text


def test_dbg_2_a_model_call_line_gives_model_tokens_and_latency() -> None:
    text = timeline(RUN)
    assert "openai/gpt-5" in text
    assert "120 tokens in" in text
    assert "33 tokens out" in text
    assert "840 ms" in text


def test_dbg_2_cost_and_stop_reason_come_from_the_matching_log_line() -> None:
    logs = [log("model_call", at=2_000, fields={"cost": 0.0123, "stop_reason": "end_turn"})]
    text = timeline(RUN, logs)
    assert "0.0123" in text
    assert "end_turn" in text


def test_dbg_2_a_gate_decision_names_its_rule_and_reason() -> None:
    text = timeline(RUN)
    assert "risky_action" in text
    assert "sending email is risky" in text


def test_dbg_2_a_refusal_names_its_rule_and_reason() -> None:
    text = timeline(
        [ev("tool_rejected", {"tool": "rm", "rule": "denied_tool", "reason": "not allowed"})]
    )
    assert "denied_tool" in text
    assert "not allowed" in text
    assert "refused" in text


def test_dbg_2_an_old_event_without_a_reason_says_it_was_not_recorded() -> None:
    text = timeline([ev("tool_called", {"tool": "ls", "args": {}})])
    assert "reason not recorded" in text
    assert "rule not recorded" in text


def test_dbg_2_an_approval_request_and_answer_name_the_rule_who_and_where() -> None:
    events = [
        ev(
            "approval_requested",
            {"tool": "rm", "summary": "delete a.txt", "reason": "deleting", "rule": "delete"},
            at=1_000,
        ),
        ev(
            "approval_answered",
            {"answer": "denied", "user": "local", "channel": "web", "device": "phone-1"},
            at=2_000,
            outcome="denied",
        ),
    ]
    text = timeline(events)
    assert "delete" in text
    assert "deleting" in text
    assert "denied" in text
    assert "local" in text
    assert "web" in text
    assert "phone-1" in text
    assert "1970-01-01 00:00:02" in text


def test_dbg_2_failures_cancellations_and_retries_are_listed() -> None:
    events = [
        ev("task_finished", {"status": "failed", "reason": "step limit reached"}, outcome="error"),
        ev("task_finished", {"status": "cancelled", "reason": "cancelled by user"}, at=2_000),
    ]
    logs = [
        log("retry", at=1_500, level="WARNING", fields={"attempt": 2}),
        log("model_call", at=1_600, level="ERROR", fields={"result": "error"}),
    ]
    text = timeline(events, logs)
    assert "step limit reached" in text
    assert "cancelled" in text
    assert "Retry" in text
    assert "Error" in text


def test_dbg_2_ordinary_log_lines_do_not_clutter_the_timeline() -> None:
    text = timeline(RUN, [log("agent_step", at=1_500)])
    assert "agent_step" not in text


def test_dbg_2_nothing_is_invented_about_the_models_hidden_reasoning() -> None:
    text = timeline(RUN).lower()
    assert "thinking" not in text
    assert "reasoning" not in text


def test_dbg_2_every_task_has_its_own_section() -> None:
    other = TaskId(uuid.uuid7())
    text = timeline_markdown(
        [TaskTrace(TASK, RUN, []), TaskTrace(other, [], [])], DebugLevel.FULL, NO_SECRETS
    )
    assert str(TASK) in text
    assert str(other) in text


# DBG 3


PRIVATE = [
    "send the budget email to bob",
    "bob@example.com",
    "the budget is 12000",
    "sent to bob: ok",
]


def test_dbg_3_summary_holds_no_private_text_but_sizes_and_hashes() -> None:
    logs = [log("note", message="reply text: hello bob", fields={"text": "hello bob"})]
    for out in (
        timeline(RUN, logs, DebugLevel.SUMMARY),
        events_jsonl([TaskTrace(TASK, RUN, logs)], DebugLevel.SUMMARY, NO_SECRETS),
    ):
        for text in (*PRIVATE, "hello bob"):
            assert text not in out
    summary = timeline(RUN, [], DebugLevel.SUMMARY)
    assert "28 chars" in summary
    assert "send_email" in summary


def test_dbg_3_summary_hash_is_stable_and_differs_for_different_text() -> None:
    first = timeline([ev("task_started", {"input": "aaaa"})], level=DebugLevel.SUMMARY)
    again = timeline([ev("task_started", {"input": "aaaa"})], level=DebugLevel.SUMMARY)
    other = timeline([ev("task_started", {"input": "bbbb"})], level=DebugLevel.SUMMARY)
    assert first == again
    assert first != other


def test_dbg_3_summary_still_keeps_the_size_of_a_tool_result() -> None:
    text = timeline(RUN, level=DebugLevel.SUMMARY)
    assert "result size 15 chars" in text


def test_dbg_3_summary_hides_approval_text_and_comments() -> None:
    events = [
        ev(
            "approval_requested",
            {"tool": "rm", "summary": "delete secret-plans.txt", "reason": "x"},
        ),
        ev("approval_answered", {"answer": "denied", "user": "local", "comment": "too private"}),
    ]
    text = timeline(events, level=DebugLevel.SUMMARY)
    assert "secret-plans" not in text
    assert "too private" not in text


def test_dbg_3_full_includes_the_text() -> None:
    text = timeline(RUN, level=DebugLevel.FULL)
    for private in PRIVATE:
        assert private in text


def test_dbg_3_the_events_file_is_one_json_object_per_line_with_the_raw_events() -> None:
    logs = [log("note", message="m", fields={"a": 1})]
    out = events_jsonl([TaskTrace(TASK, RUN, logs)], DebugLevel.FULL, NO_SECRETS)
    lines = [json.loads(line) for line in out.splitlines()]
    assert len(lines) == len(RUN) + 1
    audit = [x for x in lines if x["source"] == "audit"]
    assert [x["kind"] for x in audit] == [e.kind for e in RUN]
    assert audit[2]["detail"]["rule"] == "risky_action"
    assert audit[2]["detail"]["args"]["to"] == "bob@example.com"
    assert next(x for x in lines if x["source"] == "log")["fields"] == {"a": 1}


def test_dbg_3_summary_events_file_keeps_names_numbers_and_rules() -> None:
    out = events_jsonl([TaskTrace(TASK, RUN, [])], DebugLevel.SUMMARY, NO_SECRETS)
    lines = [json.loads(line) for line in out.splitlines()]
    call = lines[2]["detail"]
    assert call["tool"] == "send_email"
    assert call["rule"] == "risky_action"
    assert lines[1]["detail"]["tokens_in"] == 120
    assert isinstance(call["args"]["to"], str)
    assert "bob" not in call["args"]["to"]


# DBG 4

NAME = st.text(alphabet=string.ascii_letters + string.digits + "-_.", min_size=12, max_size=30)


@given(
    key=NAME,
    token=NAME,
    client=NAME,
    cookie=NAME,
    level=st.sampled_from(list(DebugLevel)),
)
def test_dbg_4_no_secret_appears_in_any_output(
    key: str, token: str, client: str, cookie: str, level: DebugLevel
) -> None:
    secrets = ["sk-" + key, "tok_" + token, "cs_" + client, "session=" + cookie]
    redactor = Redactor([Secret(s) for s in secrets])
    echoed = " and ".join(secrets)
    events = [
        ev("task_started", {"input": echoed}, actor=Actor("agent", secrets[0])),
        ev("model_call", {"model": secrets[1], "tokens_in": 1}),
        ev(
            "tool_called",
            {"tool": secrets[2], "args": {secrets[3]: [echoed]}, "rule": echoed, "reason": echoed},
        ),
        ev("tool_returned", {"tool": "t", "output": echoed, "path": echoed}),
        ev(
            "approval_answered",
            {"answer": "denied", "user": "u", "device": echoed, "comment": echoed},
        ),
        ev("something_new", {"note": echoed}),
        ev("task_finished", {"status": "failed", "reason": echoed}),
    ]
    logs = [
        log("note", message=echoed, fields={"k": echoed, "cost": echoed, "stop_reason": echoed}),
        log("retry", level="WARNING", message=echoed, fields={"x": [echoed]}),
        log("model_call", message=echoed, fields={"cost": echoed, "result": echoed}),
    ]
    config = (
        f'client_secret = "{secrets[2]}"\n'
        f'cookie = "{secrets[3]}"\n'
        f'note = "see {secrets[0]} here"  # {secrets[1]}\n'
        f'[secrets]\nopenai = "{secrets[0]}"\n'
    )
    traces = [TaskTrace(TASK, events, logs)]
    outputs = [
        timeline_markdown(traces, level, redactor),
        events_jsonl(traces, level, redactor),
        redacted_config(config, redactor),
    ]
    for out in outputs:
        for secret in secrets:
            assert secret not in out


def test_dbg_4_config_secret_values_are_removed_and_secret_names_kept() -> None:
    config = (
        'default_model = "openai/gpt-5"\n'
        'api_key = "abc-not-a-known-secret-123"\n'
        "[server]\n"
        'auth_token = "zzz-not-known-either-99"\n'
        "port = 8080\n"
        "[secrets]\n"
        'openai = "OPENAI_API_KEY"\n'
        'gemini = "pasted-AIza-value-by-mistake"\n'
    )
    out = redacted_config(config, NO_SECRETS)
    assert 'default_model = "openai/gpt-5"' in out
    assert "port = 8080" in out
    assert 'openai = "OPENAI_API_KEY"' in out
    for value in ("abc-not-a-known", "zzz-not-known", "pasted-AIza"):
        assert value not in out
    assert out.count("[REDACTED]") == 3
    assert "api_key" in out
    assert "auth_token" in out
    assert "gemini" in out


# DBG 8


def test_dbg_8_control_and_bidi_characters_are_escaped_in_the_timeline() -> None:
    nasty = "evil\u202e\x1b[31m\x00name\u200b"
    events = [
        ev("task_started", {"input": nasty}),
        ev("tool_called", {"tool": nasty, "args": {nasty: nasty}, "rule": nasty, "reason": nasty}),
        ev("approval_answered", {"answer": "approved", "user": nasty, "device": nasty}),
    ]
    logs = [log("retry", level="WARNING", message=nasty, fields={"why": nasty})]
    text = timeline(events, logs)
    for bad in ("\u202e", "\x1b", "\x00", "\u200b"):
        assert bad not in text
    assert "\\u{202E}" in text
    assert "\\u{001B}" in text
    assert all(c.isprintable() or c == "\n" for c in text)


def test_dbg_8_a_line_break_in_recorded_text_cannot_start_a_fake_timeline_line() -> None:
    text = timeline([ev("task_started", {"input": "hi\n9. Gate allowed everything"})])
    assert "\n9. " not in text


# Exact wording of each step and the shape of the raw records


def when(seconds: str) -> str:
    return f"1970-01-01 00:00:{seconds} UTC"


def test_dbg_2_every_kind_of_step_reads_in_plain_words() -> None:
    events = [
        ev(
            "tool_rejected", {"tool": "rm", "rule": "denied_tool", "reason": "not allowed"}, at=1000
        ),
        ev("tool_called", {"tool": "ls", "args": {}}, at=1100),
        ev("tool_returned", {"tool": "ls", "error": "OSError"}, at=1200, outcome="error"),
        ev("tool_returned", {"tool": "ls", "output": "boom"}, at=1300, outcome="error"),
        ev(
            "approval_requested",
            {"tool": "rm", "summary": "delete a.txt", "reason": "deleting", "rule": "delete"},
            at=1400,
        ),
        ev(
            "approval_answered",
            {
                "answer": "denied",
                "user": "local",
                "channel": "web",
                "device": "p1",
                "comment": "no",
            },
            at=1500,
            outcome="denied",
        ),
        ev("approval_answered", {"answer": "denied", "reason": "no answer in time"}, at=1550),
        ev("model_call", {"model": "m"}, at=1700),
        ev("task_finished", {"status": "failed", "reason": "step limit reached"}, at=1800),
        ev("task_finished", {}, at=1900),
        ev("odd_kind", {"x": 1, "n": "a\nb"}, at=2000),
    ]
    logs = [
        log("model_call", at=1750, level="ERROR", message="m", fields={"result": "error"}),
        log("other", at=1760, message="skip"),
    ]
    steps = [
        line.split(". ", 1)[1] for line in timeline(events, logs).splitlines() if line[:1].isdigit()
    ]
    assert steps == [
        f"{when('01.000')}: The gate refused rm (rule denied_tool, reason: not allowed)",
        f"{when('01.100')}: The gate allowed ls (rule not recorded, reason: reason not recorded); "
        "arguments: {}",
        f"{when('01.200')}: ls returned error, no output recorded (OSError)",
        f"{when('01.300')}: ls returned error, result size 4 chars: boom",
        f"{when('01.400')}: The gate asked for approval of rm (rule delete, reason: deleting); "
        "asked: delete a.txt",
        f"{when('01.500')}: Approval denied by local through web on device p1; comment: no",
        f"{when('01.550')}: Approval denied by unknown; reason: no answer in time",
        f"{when('01.700')}: Model call to m: unknown tokens in, unknown tokens out, unknown ms",
        f"{when('01.750')}: Error in model_call (agentos.core.agent): m; details: "
        '{"result": "error"}',
        f"{when('01.800')}: Task failed: step limit reached",
        f"{when('01.900')}: Task ended",
        f"{when('02.000')}: odd_kind (ok): " + '{"x": 1, "n": "a\\\\nb"}',
    ]


def test_dbg_2_a_full_run_reads_as_one_numbered_story() -> None:
    logs = [
        log("model_call", at=2000, fields={"cost": 0.0123, "stop_reason": "end_turn"}),
        log("retry", at=2500, level="WARNING", message="slow", fields={"attempt": 2}),
    ]
    assert timeline(RUN, logs) == (
        "# Debug timeline\n\nLevel: full\n\n"
        f"## Task {TASK}\n\n"
        f'1. {when("01.000")}: Request from the user: "send the budget email to bob"\n'
        f"2. {when('02.000')}: Model call to openai/gpt-5: 120 tokens in, 33 tokens out, 840 ms, "
        "cost 0.0123, stopped: end_turn\n"
        f"3. {when('02.500')}: Retry (agentos.core.agent): slow; details: "
        '{"attempt": 2}\n'
        f"4. {when('03.000')}: The gate allowed send_email (rule risky_action, reason: sending "
        'email is risky); arguments: {"to": "bob@example.com", "body": "the budget is 12000"}\n'
        f"5. {when('04.000')}: send_email returned ok, result size 15 chars: sent to bob: ok\n"
        f"6. {when('05.000')}: Task succeeded\n"
    )


def test_dbg_3_a_summary_run_shows_only_sizes_and_hashes_for_text() -> None:
    logs = [log("retry", at=2500, level="WARNING", message="slow", fields={"attempt": 2})]
    text = timeline(RUN, logs, DebugLevel.SUMMARY)
    assert text == (
        "# Debug timeline\n\nLevel: summary\n\n"
        f"## Task {TASK}\n\n"
        f'1. {when("01.000")}: Request from the user: "[28 chars, #3029369912ff]"\n'
        f"2. {when('02.000')}: Model call to openai/gpt-5: 120 tokens in, 33 tokens out, 840 ms\n"
        f"3. {when('02.500')}: Retry (agentos.core.agent): [4 chars, #5e0cf7bd1dfa]; details: "
        '{"attempt": 2}\n'
        f"4. {when('03.000')}: The gate allowed send_email (rule risky_action, reason: sending "
        'email is risky); arguments: {"to": "[15 chars, #5ff860bf1190]", '
        '"body": "[19 chars, #977b1e11e067]"}\n'
        f"5. {when('04.000')}: send_email returned ok, result size 15 chars: "
        "[15 chars, #83c8315b50e1]\n"
        f"6. {when('05.000')}: Task succeeded\n"
    )


def test_dbg_2_log_lines_and_events_are_merged_by_time_with_the_event_first_on_a_tie() -> None:
    events = [ev("task_started", {"input": "a"}, at=5_000), ev("task_finished", {}, at=1_000)]
    logs = [log("retry", at=5_000, message="r"), log("retry", at=500, message="early")]
    text = timeline(events, logs)
    assert text.index("early") < text.index("Task ended") < text.index("Request")
    assert text.index("Request") < text.index("Retry (agentos.core.agent): r")


def test_dbg_3_summary_records_keep_ids_names_and_numbers_and_hide_text() -> None:
    logs = [log("retry", at=2500, level="WARNING", message="slow", fields={"attempt": 2})]
    out = events_jsonl([TaskTrace(TASK, RUN[:3], logs)], DebugLevel.SUMMARY, NO_SECRETS)
    records = [json.loads(line) for line in out.splitlines()]
    for record, event in zip([records[0], records[1], records[3]], RUN[:3], strict=True):
        assert record.pop("id") == str(event.id)
    assert records == [
        {
            "source": "audit",
            "task": str(TASK),
            "at": 1000,
            "user": "local",
            "actor": {"kind": "agent", "name": "main"},
            "kind": "task_started",
            "outcome": "ok",
            "detail": {"input": "[28 chars, #3029369912ff]"},
        },
        {
            "source": "audit",
            "task": str(TASK),
            "at": 2000,
            "user": "local",
            "actor": {"kind": "agent", "name": "main"},
            "kind": "model_call",
            "outcome": "ok",
            "detail": RUN[1].detail,
        },
        {
            "source": "log",
            "task": str(TASK),
            "at": 2500,
            "level": "WARNING",
            "logger": "agentos.core.agent",
            "event": "retry",
            "step": 1,
            "message": "[4 chars, #5e0cf7bd1dfa]",
            "fields": {"attempt": 2},
        },
        {
            "source": "audit",
            "task": str(TASK),
            "at": 3000,
            "user": "local",
            "actor": {"kind": "agent", "name": "main"},
            "kind": "tool_called",
            "outcome": "ok",
            "detail": {
                "tool": "send_email",
                "args": {"to": "[15 chars, #5ff860bf1190]", "body": "[19 chars, #977b1e11e067]"},
                "rule": "risky_action",
                "reason": "sending email is risky",
            },
        },
    ]


def test_dbg_4_the_redacted_config_keeps_every_other_setting_as_valid_toml() -> None:
    config = """
a = true
off = false
n = 3
f = 1.5
l = [1, "x", {k = 2}]
when = 1979-05-27
"odd name" = "v"
secret_thing = "zz"
[s.t]
v = "q"
[secrets]
openai = "OPENAI_API_KEY"
"""
    out = redacted_config(config, NO_SECRETS)
    parsed = tomllib.loads(out)
    assert parsed == {
        "a": True,
        "off": False,
        "n": 3,
        "f": 1.5,
        "l": [1, "x", {"k": 2}],
        "when": datetime.date(1979, 5, 27),
        "odd name": "v",
        "secret_thing": "[REDACTED]",
        "s": {"t": {"v": "q"}},
        "secrets": {"openai": "OPENAI_API_KEY"},
    }


def test_dbg_4_a_config_that_is_not_toml_is_left_out_whole() -> None:
    out = redacted_config("api_key = sk-abc123456789 [", NO_SECRETS)
    assert "sk-abc" not in out
    assert tomllib.loads(out) == {}


def test_dbg_4_a_known_secret_inside_an_ordinary_setting_is_removed() -> None:
    redactor = Redactor([Secret("hunter2-hunter2")])
    out = redacted_config('note = "x hunter2-hunter2 y"\n', redactor)
    assert tomllib.loads(out) == {"note": "x [REDACTED] y"}


# Gaps the mutation run found


def test_dbg_2_each_model_call_takes_its_cost_from_its_own_log_line() -> None:
    events = [
        ev("model_call", {"model": "m"}, at=1000),
        ev("model_call", {"model": "m"}, at=2000),
        ev("model_call", {"model": "m"}, at=3000),
    ]
    logs = [
        log("note", at=900, fields={"cost": 9.0}),
        log("model_call", at=950, level="ERROR", fields={"result": "error", "cost": 8.0}),
        log("model_call", at=1000, fields={"cost": 1.5}),
        log("model_call", at=2000, fields={"cost": 2.5}),
        log("model_call", at=3000, fields={"cost": 3.5}),
    ]
    text = timeline(events, logs)
    assert "cost 1.5" in text
    assert "cost 2.5" in text
    assert "cost 3.5" in text
    assert "cost 9.0" not in text
    assert "cost 8.0" not in text


def test_dbg_2_cost_and_stop_reason_in_the_audit_event_win_over_the_log_line() -> None:
    events = [ev("model_call", {"model": "m", "cost": 0.5, "stop_reason": "length"})]
    logs = [log("model_call", fields={"cost": 7.0, "stop_reason": "end_turn"})]
    text = timeline(events, logs)
    assert "cost 0.5, stopped: length" in text


def test_dbg_2_a_step_that_names_nothing_says_unknown_instead_of_guessing() -> None:
    events = [
        ev("tool_called", {}),
        ev("model_call", {}),
        ev("approval_requested", {"tool": "x"}),
        ev("approval_answered", {}),
        ev("task_finished", {"status": "failed"}),
    ]
    text = timeline(events)
    assert "allowed unknown tool (" in text
    assert "Model call to unknown model:" in text
    assert "asked: not recorded" in text
    assert "Approval unknown by unknown" in text
    assert "Task failed\n" in text


def test_dbg_2_an_error_level_log_line_is_an_error_even_without_a_result_field() -> None:
    assert "Error in" in timeline([], [log("boom", level="ERROR", message="bad")])


def test_dbg_2_a_failed_result_is_an_error_even_at_info_level() -> None:
    assert "Error in" in timeline([], [log("tool_call", fields={"result": "error"})])


def test_dbg_2_a_returned_tool_without_output_or_error_says_so_plainly() -> None:
    text = timeline([ev("tool_returned", {"tool": "ls"})])
    assert "ls returned ok, no output recorded\n" in text


def test_dbg_2_non_ascii_text_is_shown_as_written() -> None:
    text = timeline([ev("task_started", {"input": "caf\u00e9"})])
    assert "caf\u00e9" in text


def test_dbg_3_a_list_of_texts_in_tool_arguments_is_hidden_in_a_summary() -> None:
    event = ev("tool_called", {"tool": "t", "args": {"to": ["a@x.com", "b@x.com"]}})
    out = events_jsonl([TaskTrace(TASK, [event], [])], DebugLevel.SUMMARY, NO_SECRETS)
    assert "@x.com" not in out
    assert out.count("chars") == 2


def test_dbg_3_a_log_line_without_a_task_is_kept_without_one_even_with_secrets() -> None:
    line = LogLine(Timestamp(1), "INFO", "x", "note", None, None, "m", {})
    redactor = Redactor([Secret("hunter2-hunter2")])
    record = json.loads(events_jsonl([TaskTrace(TASK, [], [line])], DebugLevel.FULL, redactor))
    assert record["task"] is None


def test_dbg_4_config_values_of_every_kind_survive_and_stay_valid_toml() -> None:
    config = """
unicode = "caf\u00e9"
"na\u00efve name" = 1
many = [{a = 1, b = 2}, {c = 3}]
when = 1979-05-27T07:32:00Z
[secrets]
my_api_key = "MY_API_KEY"
"""
    parsed = tomllib.loads(redacted_config(config, NO_SECRETS))
    assert parsed["unicode"] == "caf\u00e9"
    assert parsed["na\u00efve name"] == 1
    assert parsed["many"] == [{"a": 1, "b": 2}, {"c": 3}]
    assert parsed["when"] == datetime.datetime(1979, 5, 27, 7, 32, tzinfo=datetime.UTC)
    assert parsed["secrets"] == {"my_api_key": "MY_API_KEY"}
