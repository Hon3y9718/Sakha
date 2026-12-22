"""Acceptance tests for what every start shares (docs/PLAN.md, STA 5)."""

from pathlib import Path

from agentos.cli.startup import start_up
from tests.support.terminal import configured


def test_sta_5_startup_reports_where_the_key_came_from_for_the_screens_that_show_it(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    started = start_up(term.env())
    assert started.key_source == "environment"
    assert started.key is not None
    assert started.config.model.model == "gpt-test"
    assert started.home == term.agentos


def test_sta_5_a_provider_that_needs_no_key_starts_with_none_and_no_source(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "ollama:llama3"\n')
    term.environ = {}
    started = start_up(term.env())
    assert (started.key, started.key_source) == (None, None)
