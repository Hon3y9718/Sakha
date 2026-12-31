"""Acceptance tests for what every start shares (docs/PLAN.md, STA 5)."""

from pathlib import Path

import pytest

from agentos.cli.runtime import StartupError
from agentos.cli.startup import start_up
from agentos.core.models import DEFAULT_MODEL, SUGGESTED_MODELS, ModelSpec, Provider
from tests.support.terminal import KEY, Terminal, configured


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


# MODEL 2: no config means the built-in default, with no questions


def test_model_2_with_no_config_it_starts_on_the_default_without_a_question_or_a_file(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)  # no answers: any question would fail the test
    term.environ = {"OPENAI_API_KEY": KEY}
    started = start_up(term.env())
    assert started.config.model == DEFAULT_MODEL
    assert started.key is not None
    assert not (term.agentos / "config.toml").exists()


def test_model_2_with_no_config_and_no_terminal_it_still_starts_on_the_default(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {"OPENAI_API_KEY": KEY}
    assert start_up(term.env()).config.model == DEFAULT_MODEL


def test_model_2_a_config_that_exists_still_decides_the_model(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "gemini:gemini-2.5-pro"\n', GEMINI_API_KEY=KEY)
    assert start_up(term.env()).config.model == ModelSpec(Provider.GEMINI, "gemini-2.5-pro")


# MODEL 3: no key means add one or use another provider


def test_model_3_enter_instead_of_a_key_then_a_provider_runs_on_that_providers_suggestion(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "", "y", "", "gemini", KEY)
    started = start_up(term.env())
    assert started.config.model == ModelSpec(Provider.GEMINI, SUGGESTED_MODELS[Provider.GEMINI][0])
    assert started.key is not None
    assert ("agentos", "GEMINI_API_KEY") in term.keychain.items
    assert KEY not in term.printed


def test_model_3_a_provider_whose_key_is_already_there_needs_no_second_key(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "", "y", "", "2")  # then Enter, then the second provider in the list
    chosen = list(Provider)[1]
    term.environ = {f"{chosen.value.upper()}_API_KEY": KEY}
    started = start_up(term.env())
    assert started.config.model.provider is chosen
    assert term.keychain.items == {}


def test_model_3_quitting_the_provider_list_exits_with_no_key_added(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "", "y", "", "q")
    with pytest.raises(StartupError, match="no key was added"):
        start_up(term.env())


def test_model_3_a_key_pasted_at_the_prompt_is_used_for_the_default_provider(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "", "y", KEY)
    started = start_up(term.env())
    assert started.config.model == DEFAULT_MODEL
    assert ("agentos", "OPENAI_API_KEY") in term.keychain.items


def test_model_3_with_no_terminal_and_no_key_it_says_to_run_agentos_keys(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    with pytest.raises(StartupError, match="agentos keys"):
        start_up(term.env())
