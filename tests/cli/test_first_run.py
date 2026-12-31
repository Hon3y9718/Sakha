"""Acceptance tests for the first-run config file (PLAN SET 1 and 2)."""

import stat
from pathlib import Path

from agentos.cli.startup import start_up
from agentos.core.config import parse_config
from agentos.core.models import Provider
from agentos.core.settings import default_config_text
from tests.support.terminal import KEY, Terminal


def fresh(tmp_path: Path, *answers: str) -> Terminal:
    term = Terminal(tmp_path, *answers)
    term.environ = {}
    return term


def test_set_1_a_first_key_added_by_keys_writes_the_default_file_for_its_provider(
    tmp_path: Path,
) -> None:
    term = fresh(tmp_path, "gemini", KEY)
    assert term.run("keys") == 0
    path = term.agentos / "config.toml"
    assert path.read_text() == default_config_text(Provider.GEMINI)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert parse_config(path.read_text()).model.provider is Provider.GEMINI
    assert KEY not in path.read_text()
    term.out.clear()
    assert term.run("config", "diff") == 0
    assert term.out == []


def test_set_1_a_first_key_typed_when_the_chat_starts_writes_the_default_file(
    tmp_path: Path,
) -> None:
    term = fresh(tmp_path, KEY)
    start_up(term.env())
    assert (term.agentos / "config.toml").read_text() == default_config_text(Provider.OPENAI)


def test_set_1_a_key_given_up_on_writes_no_file(tmp_path: Path) -> None:
    term = fresh(tmp_path, "q")
    assert term.run("keys") == 1
    assert not (term.agentos / "config.toml").exists()


def test_set_1_an_existing_file_is_never_replaced_when_a_key_is_added(tmp_path: Path) -> None:
    term = fresh(tmp_path, "openai", KEY)
    term.agentos.mkdir(mode=0o700)
    (term.agentos / "config.toml").write_text('model = "openai:gpt-test"\n')
    assert term.run("keys") == 0
    assert (term.agentos / "config.toml").read_text() == 'model = "openai:gpt-test"\n'


def test_set_1_choosing_ollama_with_no_file_asks_no_key_and_writes_the_default_file(
    tmp_path: Path,
) -> None:
    term = fresh(tmp_path, "", "ollama")
    started = start_up(term.env())
    assert started.key is None
    assert (term.agentos / "config.toml").read_text() == default_config_text(Provider.OLLAMA)


def test_set_1_setup_on_a_fresh_home_writes_the_full_default_file(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    term = fresh(tmp_path, "openai", "", "y", "y", KEY, str(tmp_path / "work"), "", "y")
    assert term.run("setup") == 0
    text = (term.agentos / "config.toml").read_text()
    assert "config_version = 1" in text
    assert "max_output_tokens = 4096" in text
    assert KEY not in text
