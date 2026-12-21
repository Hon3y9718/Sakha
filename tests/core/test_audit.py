"""Acceptance tests for audit events (docs/PLAN.md, AUD 9)."""

import uuid

import pytest

from agentos.core.audit import Actor, AuditError, AuditEvent
from agentos.core.ids import UserId
from agentos.core.time import Timestamp


def make(kind: str) -> AuditEvent:
    return AuditEvent(
        id=uuid.uuid7(),
        at=Timestamp(0),
        user=UserId.local(),
        task=None,
        actor=Actor("system", ""),
        kind=kind,
        outcome="ok",
        detail={},
    )


# AUD 9


@pytest.mark.parametrize(
    "kind",
    ["", "Tool", "1step", "has space", "a" * 65, "new\nline", "caf" + chr(0xE9), "tool-called"],
)
def test_aud_9_a_bad_event_kind_is_rejected(kind: str) -> None:
    with pytest.raises(AuditError):
        make(kind)


def test_aud_9_kinds_of_up_to_64_lowercase_letters_digits_and_underscores_are_accepted() -> None:
    for kind in ("tool_called", "a", "a" * 64, "step_2"):
        assert make(kind).kind == kind
