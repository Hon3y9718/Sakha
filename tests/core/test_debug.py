"""Acceptance tests for the debug timeline, events file and redacted config (docs/PLAN.md, DBG)."""

import json
import string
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
