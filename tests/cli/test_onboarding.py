"""Acceptance tests for the first-run onboarding in the terminal (docs/PLAN.md, SET 19)."""

from dataclasses import replace
from pathlib import Path

import pytest

from agentos.cli.keys import add_key
from agentos.cli.onboarding import key_question_lines
from agentos.cli.runtime import StartupError
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.startup import start_up
from agentos.core.config import default_secret_name
from agentos.core.models import PROVIDER_PAGES, SUGGESTED_MODELS, ModelSpec, Provider
from tests.support.keychain import FakeKeychain
from tests.support.terminal import KEY, Terminal

NEEDS_KEY = [p for p in Provider if p is not Provider.OLLAMA]


def first_run(tmp_path: Path, *answers: str, **environ: str) -> Terminal:
    term = Terminal(tmp_path, *answers)
    term.environ = dict(environ)
    return term


@pytest.mark.parametrize("provider", NEEDS_KEY)
def test_set_19_the_key_question_names_provider_secret_model_storage_and_key_page(
    provider: Provider,
) -> None:
    said: list[str] = []
    store = LayeredSecretStore(environ={}, dotenv=None, keychain=FakeKeychain(), warn=said.append)
    add_key(
        store,
        {},
        ask=lambda _prompt: "",
        ask_secret=lambda _prompt: KEY,
        say=said.append,
        interactive=True,
        provider=provider,
    )
    shown = "\n".join(said)
    page = PROVIDER_PAGES[provider]
    assert (
        f"AgentOS needs your {page.display_name} API key ({default_secret_name(provider)})" in shown
    )
    assert f"to talk to {provider.value}:{SUGGESTED_MODELS[provider][0]}" in shown
    assert page.key_page.startswith("https://")
    assert page.key_page in shown
    assert "keychain" in shown
    assert "keys.env" in shown
    assert "never shown or logged" in shown
    assert "another provider" in shown
    assert KEY not in shown


def test_set_19_every_provider_that_needs_a_key_has_a_name_and_an_https_key_page() -> None:
    for provider in NEEDS_KEY:
        page = PROVIDER_PAGES[provider]
        assert page.display_name.strip()
        assert page.key_page.startswith("https://")


def test_set_19_the_first_run_shows_a_welcome_and_numbered_steps_then_what_to_type_next(
    tmp_path: Path,
) -> None:
    term = first_run(tmp_path, "", "y", KEY)
    start_up(term.env())
    shown = "\n".join(term.err)
    assert "Welcome to AgentOS" in shown
    positions = [shown.index(marker) for marker in ("1.", "2.", "3.")]
    assert positions == sorted(positions)
    assert "OpenAI API key (OPENAI_API_KEY)" in shown
    last = shown.splitlines()[-1]
    for command in ("agentos", "agentos serve", "agentos --help", "openai:gpt-4.1-mini"):
        assert command in last
    assert KEY not in term.printed


def test_set_19_the_key_is_asked_for_only_through_the_hidden_input(tmp_path: Path) -> None:
    term = first_run(tmp_path, "", "y")
    hidden: list[str] = []

    def ask_secret(prompt: str) -> str:
        hidden.append(prompt)
        return KEY

    start_up(replace(term.env(), ask_secret=ask_secret))
    assert len(hidden) == 1
    assert KEY not in term.printed


def test_set_19_there_are_no_colour_codes_when_no_colour_is_set(tmp_path: Path) -> None:
    term = first_run(tmp_path, "", "y", KEY, TERM="xterm-256color", NO_COLOR="1")
    start_up(term.env())
    assert "\x1b" not in term.printed


def test_set_19_a_terminal_that_supports_colour_gets_it(tmp_path: Path) -> None:
    term = first_run(tmp_path, "", "y", KEY, TERM="xterm-256color")
    start_up(term.env())
    assert "\x1b[" in term.printed


def test_set_19_a_terminal_that_cannot_show_colour_gets_none(tmp_path: Path) -> None:
    term = first_run(tmp_path, "", "y", KEY, TERM="dumb")
    start_up(term.env())
    assert "\x1b" not in term.printed


def test_set_19_with_no_terminal_it_prints_the_plain_steps_and_exits_2(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {"TERM": "xterm-256color"}
    assert term.run("run", "hello") == 2
    shown = term.printed
    assert "OpenAI" in shown
    assert "OPENAI_API_KEY" in shown
    assert "https://platform.openai.com" in shown
    assert "agentos keys" in shown
    assert "\x1b" not in shown
    assert "Field required" not in shown


@pytest.mark.parametrize(("may_skip", "words"), [(True, "press Enter"), (False, "agentos keys")])
def test_set_19_the_last_line_says_how_to_use_another_provider_for_this_kind_of_prompt(
    may_skip: bool, words: str
) -> None:
    model = ModelSpec(Provider.OPENAI, "gpt-4.1-mini")
    lines = key_question_lines(
        Provider.OPENAI, model, "OPENAI_API_KEY", may_skip=may_skip, colour=False
    )
    assert words in lines[-1]
    assert "\x1b[" not in "".join(lines)


def test_set_19_with_colour_the_heading_is_bold_and_the_key_page_is_underlined() -> None:
    model = ModelSpec(Provider.OPENAI, "gpt-4.1-mini")
    lines = key_question_lines(Provider.OPENAI, model, "OPENAI_API_KEY", may_skip=True, colour=True)
    assert lines[0].startswith("\x1b[1m")
    assert "Step 2 of 3: paste the key" in lines[0]
    page = next(line for line in lines if line.startswith("Get one at "))
    assert page.startswith("Get one at \x1b[")
    assert PROVIDER_PAGES[Provider.OPENAI].key_page in page


def test_onb_2_the_first_run_asks_the_same_two_questions_as_setup_then_continues(
    tmp_path: Path,
) -> None:
    term = first_run(tmp_path, "", "y", KEY)  # a third question would run out of answers
    started = start_up(term.env())
    assert started.key is not None
    assert term.answers == []


def test_onb_2_enter_instead_of_a_key_goes_back_to_the_provider_question(tmp_path: Path) -> None:
    term = first_run(tmp_path, "", "y", "", "gemini", KEY)
    started = start_up(term.env())
    assert started.config.model.provider is Provider.GEMINI
    assert KEY not in term.printed


def test_onb_5_with_no_terminal_nothing_is_asked_or_written(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {}
    with pytest.raises(StartupError, match="agentos keys"):
        start_up(term.env())
    assert not (term.agentos / "config.toml").exists()
    assert term.keychain.items == {}


def test_set_19_the_welcome_and_the_last_line_are_coloured_on_a_colour_terminal(
    tmp_path: Path,
) -> None:
    term = first_run(tmp_path, "", "y", KEY, TERM="xterm-256color")
    start_up(term.env())
    assert term.err[0].startswith("\x1b[")
    assert "Welcome to AgentOS" in term.err[0]
    assert term.err[-1].startswith("\x1b[")
    assert "done" in term.err[-1]


def test_set_19_the_no_terminal_steps_name_the_model_the_key_is_for(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {}
    with pytest.raises(StartupError) as caught:
        start_up(term.env())
    assert "to talk to openai:" in str(caught.value)
    assert "export OPENAI_API_KEY=" in str(caught.value)
