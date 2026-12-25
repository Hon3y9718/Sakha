"""Acceptance tests for the store of confirmed tool fingerprints (CONN 5, 14, 15)."""

import sqlite3
import stat
from pathlib import Path

import pytest

from agentos.core.audit import AuditEvent
from agentos.core.connectors import ConnectorError, McpTool, ReviewStatus, fingerprint, review
from agentos.core.ids import UserId
from agentos.core.time import Timestamp
from agentos.store.connectors import ConnectorStoreError, SqliteConnectorStore
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock

T0 = 1_766_000_000_000
FP_A = "a" * 64
FP_B = "b" * 64


def make(
    tmp_path: Path, audit: ListAuditLog | None = None
) -> tuple[SqliteConnectorStore, ListAuditLog, FixedClock]:
    log = audit or ListAuditLog()
    clock = FixedClock(Timestamp(T0))
    return SqliteConnectorStore(tmp_path / "agentos.db", clock, UserId("me"), log), log, clock


def tool(description: str = "reads") -> McpTool:
    return McpTool("read_page", description, {"type": "object"}, {})


def detail(event: AuditEvent) -> dict[str, object]:
    return dict(event.detail)


def test_conn_14_a_confirmed_tool_reads_back_and_survives_reopening(tmp_path: Path) -> None:
    store, _, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    store.confirm("notes", "write_page", FP_B)
    store.confirm("other", "read_page", FP_B)
    reopened, _, _ = make(tmp_path)
    assert reopened.confirmed("notes") == {"read_page": FP_A, "write_page": FP_B}
    assert reopened.confirmed("other") == {"read_page": FP_B}
    assert reopened.confirmed("nobody") == {}


def test_conn_14_the_stored_fingerprints_are_what_review_takes(tmp_path: Path) -> None:
    store, _, _ = make(tmp_path)
    store.confirm("notes", "read_page", fingerprint(tool()))
    entries = review(store.confirmed("notes"), [tool(), tool("changed")])
    assert [e.status for e in entries] == [ReviewStatus.CONFIRMED, ReviewStatus.CHANGED]


def test_conn_14_the_time_of_confirming_is_kept(tmp_path: Path) -> None:
    store, _, clock = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    clock.advance(5000)
    store.confirm("notes", "read_page", FP_B)
    rows = sqlite3.connect(tmp_path / "agentos.db").execute("SELECT confirmed_at FROM fingerprints")
    assert rows.fetchall() == [(T0 + 5000,)]


def test_conn_15_confirming_again_replaces_the_old_fingerprint(tmp_path: Path) -> None:
    store, _, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    store.confirm("notes", "read_page", FP_B)
    assert store.confirmed("notes") == {"read_page": FP_B}


def test_conn_15_reading_never_changes_a_fingerprint(tmp_path: Path) -> None:
    store, log, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    store.confirmed("notes")
    review(store.confirmed("notes"), [tool("changed")])
    assert store.confirmed("notes") == {"read_page": FP_A}
    assert len(log.events) == 1


def test_conn_14_confirming_is_audited_with_old_and_new_fingerprints(tmp_path: Path) -> None:
    store, log, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    store.confirm("notes", "read_page", FP_B)
    first, second = log.events
    assert (first.actor.kind, first.outcome, first.user, first.at.millis) == (
        "user",
        "ok",
        UserId("me"),
        T0,
    )
    assert first.kind == second.kind == "connector_tool_confirmed"
    assert detail(first) == {"connector": "notes", "tool": "read_page", "old": None, "new": FP_A}
    assert detail(second) == {"connector": "notes", "tool": "read_page", "old": FP_A, "new": FP_B}


def test_conn_14_when_the_audit_event_cannot_be_written_a_confirm_changes_nothing(
    tmp_path: Path,
) -> None:
    store, _, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    broken, _, _ = make(tmp_path, ListAuditLog(fail_on="connector_tool_confirmed"))
    with pytest.raises(ConnectorStoreError):
        broken.confirm("notes", "read_page", FP_B)
    with pytest.raises(ConnectorStoreError):
        broken.confirm("notes", "other_tool", FP_B)
    assert store.confirmed("notes") == {"read_page": FP_A}


def test_conn_5_forgetting_deletes_only_that_connectors_fingerprints(tmp_path: Path) -> None:
    store, log, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    store.confirm("notes", "write_page", FP_B)
    store.confirm("other", "read_page", FP_B)
    store.forget("notes")
    assert store.confirmed("notes") == {}
    assert store.confirmed("other") == {"read_page": FP_B}
    event = log.events[-1]
    assert (event.kind, event.actor.kind, event.outcome) == ("connector_forgotten", "user", "ok")
    assert detail(event) == {
        "connector": "notes",
        "tools": {"read_page": FP_A, "write_page": FP_B},
    }
    assert len(log.events) == 4  # the confirm events stay


def test_conn_5_when_the_audit_event_cannot_be_written_a_forget_changes_nothing(
    tmp_path: Path,
) -> None:
    store, _, _ = make(tmp_path)
    store.confirm("notes", "read_page", FP_A)
    broken, _, _ = make(tmp_path, ListAuditLog(fail_on="connector_forgotten"))
    with pytest.raises(ConnectorStoreError):
        broken.forget("notes")
    assert store.confirmed("notes") == {"read_page": FP_A}


def test_conn_5_forgetting_never_deletes_stored_audit_records(tmp_path: Path) -> None:
    from agentos.core.secrets import Redactor
    from agentos.store.audit import SqliteAuditLog

    audit = SqliteAuditLog(tmp_path / "agentos.db", Redactor([]))
    clock = FixedClock(Timestamp(T0))
    store = SqliteConnectorStore(tmp_path / "agentos.db", clock, UserId("me"), audit)
    store.confirm("notes", "read_page", FP_A)
    store.forget("notes")
    kinds = [e.kind for e in audit.without_task()]
    assert kinds == ["connector_tool_confirmed", "connector_forgotten"]


def test_conn_14_names_reaching_the_audit_log_have_no_control_characters(tmp_path: Path) -> None:
    store, log, _ = make(tmp_path)
    store.confirm("notes", "bad\x1b[2Jtool\u202e", FP_A)
    for event in log.events:
        text = repr(event.detail)
        assert "\x1b" not in text
        assert "\u202e" not in text
    with pytest.raises(ConnectorError):
        store.confirm("bad\nname", "read_page", FP_A)
    with pytest.raises(ConnectorError):
        store.forget("Bad Name")
    assert len(log.events) == 1


def test_conn_14_the_database_file_is_private_to_its_owner(tmp_path: Path) -> None:
    make(tmp_path)
    assert stat.S_IMODE((tmp_path / "agentos.db").stat().st_mode) == 0o600


def test_conn_14_a_change_that_fails_after_the_audit_is_audited_as_an_error(
    tmp_path: Path,
) -> None:
    store, log, _ = make(tmp_path)
    db = sqlite3.connect(tmp_path / "agentos.db")
    db.execute(
        "CREATE TRIGGER stuck BEFORE INSERT ON fingerprints BEGIN SELECT RAISE(ABORT, 'x'); END"
    )
    db.commit()
    with pytest.raises(ConnectorStoreError):
        store.confirm("notes", "read_page", FP_A)
    assert store.confirmed("notes") == {}
    assert [e.outcome for e in log.events] == ["ok", "error"]
    assert detail(log.events[1]) == detail(log.events[0])
