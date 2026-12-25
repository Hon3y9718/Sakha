"""Acceptance tests for today's tokens and unpriced calls, counted from the log (PLAN SET 3, 4)."""

import logging
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from agentos.core.logctx import ContextFilter, log_event
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.store.logs import SqliteLogHandler

LOGGER = logging.getLogger("agentos.test.tokens")


@pytest.fixture
def handler(tmp_path: Path) -> Iterator[SqliteLogHandler]:
    found = SqliteLogHandler(tmp_path / "agentos.db", Redactor([]))
    found.addFilter(ContextFilter())
    LOGGER.setLevel(logging.DEBUG)
    LOGGER.addHandler(found)
    yield found
    LOGGER.removeHandler(found)
    found.close()


def test_set_4_tokens_since_adds_input_and_output_of_every_call_priced_or_not(
    handler: SqliteLogHandler,
) -> None:
    now = int(time.time() * 1000)
    log_event(LOGGER, "model_call", tokens_in=10, tokens_out=5, cost=0.5)
    log_event(LOGGER, "model_call", tokens_in=100, tokens_out=20, cost=None)
    log_event(LOGGER, "model_call", tokens_in=None, tokens_out=None, cost=None, result="timeout")
    log_event(LOGGER, "tool_call", tokens_in=999, tokens_out=999)
    assert handler.tokens_since(Timestamp(now - 1000)) == 135
    assert handler.tokens_since(Timestamp(now + 60_000)) == 0


def test_set_3_unpriced_calls_since_counts_finished_calls_with_no_cost(
    handler: SqliteLogHandler,
) -> None:
    now = int(time.time() * 1000)
    log_event(LOGGER, "model_call", tokens_in=1, tokens_out=1, cost=0.5, result="ok")
    log_event(LOGGER, "model_call", tokens_in=1, tokens_out=1, cost=None, result="ok")
    log_event(LOGGER, "model_call", tokens_in=1, tokens_out=1, cost=None, result="ok")
    log_event(LOGGER, "model_call", tokens_in=None, tokens_out=None, cost=None, result="timeout")
    assert handler.unpriced_calls_since(Timestamp(now - 1000)) == 2
    assert handler.unpriced_calls_since(Timestamp(now + 60_000)) == 0
