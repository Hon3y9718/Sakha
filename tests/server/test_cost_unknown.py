"""Acceptance tests for cost unknown in the monitor (docs/PLAN.md, SET 3)."""

from decimal import Decimal

from agentos.server.metrics import Metrics, monitor_lines
from agentos.store.logs import ModelCalls


def test_set_3_the_monitor_says_cost_unknown_for_unpriced_calls_and_never_zero_dollars() -> None:
    calls = ModelCalls(2, 20, 4, 100)
    unpriced = Metrics(0, 0, {}, 0, calls, Decimal(0), Decimal(0), 5, True, 24, 2, 2)
    assert "spend: cost unknown today, cost unknown this month" in monitor_lines(unpriced)
    mixed = Metrics(0, 0, {}, 0, calls, Decimal("0.50"), Decimal("0.50"), 5, True, 24, 1, 1)
    expected = "spend: $0.50 (some calls unpriced) today, $0.50 (some calls unpriced) this month"
    assert expected in monitor_lines(mixed)
