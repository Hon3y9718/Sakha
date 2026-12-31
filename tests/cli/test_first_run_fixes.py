"""Acceptance tests for config that works at first use (docs/PLAN.md, SET 18 and 20)."""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from agentos.cli.home import (
    add_allowed_domain,
    add_allowed_folder,
    add_trusted_command,
    parse_home_config,
    set_default_model,
)
from agentos.cli.runtime import build_runtime
from agentos.cli.startup import start_up
from agentos.cli.wizards import doctor_lines
from agentos.core.config import ConfigError, parse_config
from agentos.core.ids import UserId
from agentos.core.models import ModelSpec, Provider
from agentos.core.secrets import Secret
from agentos.core.time import Timestamp
from agentos.store.grants import GrantStore
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.terminal import KEY, Terminal, configured

GRANTS_ONLY_FOLDER = "work"


def grant(home: Path, user: Path) -> None:
    folder = user / "Desktop"
    folder.mkdir(exist_ok=True)
    GrantStore(
        home,
        user_home=user,
        user=UserId.local(),
        clock=FixedClock(Timestamp(1_766_000_000_000)),
        audit=ListAuditLog(),
    ).add(folder, "read", "cli")


def grants_only(tmp_path: Path, **environ: str) -> Terminal:
    """The home the owner ended up with: a grant was saved before any other setting."""
    term = Terminal(tmp_path)
    term.environ = {"OPENAI_API_KEY": KEY, **environ}
    term.agentos.mkdir(mode=0o700)
    (term.agentos / "config.toml").write_text(
        '[[grants.folder]]\npath = "/x"\nmode = "read"\ngiven_at = 1\nchannel = "cli"\n'
    )
    (term.agentos / "config.toml").chmod(0o600)
    return term


# SET 18: a file AgentOS writes itself always parses


WRITERS: dict[str, Callable[[Path, Path], object]] = {
    "grant": grant,
    "trusted": lambda home, _user: add_trusted_command(home, "zzcmd now"),
    "domain": lambda home, _user: add_allowed_domain(home, "zz.example.org"),
    "folder": lambda home, _user: add_allowed_folder(home, "/zzfolder"),
    "model": lambda home, _user: set_default_model(home, ModelSpec(Provider.OPENAI, "gpt-4.1")),
}


@pytest.mark.parametrize("name", WRITERS)
def test_set_18_a_change_made_with_no_config_file_leaves_a_complete_file_that_parses(
    tmp_path: Path, name: str
) -> None:
    home = tmp_path / ".agentos"
    home.mkdir(mode=0o700)
    WRITERS[name](home, tmp_path)
    text = (home / "config.toml").read_text()
    config = parse_config(text)
    assert config.model.provider is Provider.OPENAI
    assert "[server]" in text  # the full default file, not only the one change


def test_set_18_adding_a_connector_with_no_config_file_leaves_a_complete_file(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "y", "n")
    assert term.run("connectors", "add", "notes", "--", "server") == 0
    text = (term.agentos / "config.toml").read_text()
    assert "notes" in parse_config(text).connectors.mcp
    assert "[server]" in text


def test_set_18_a_file_with_only_grants_lets_the_server_and_the_chat_start(
    tmp_path: Path,
) -> None:
    term = grants_only(tmp_path)
    started = start_up(term.env())
    assert started.config.model == ModelSpec(Provider.OPENAI, "gpt-4.1-mini")
    runtime = asyncio.run(
        build_runtime(
            started.config,
            home=started.home,
            user_home=tmp_path,
            key=Secret(KEY),
            transport=term.transport,
            trash=lambda _path: None,
        )
    )
    runtime.close()


def test_set_18_the_default_model_follows_the_provider_whose_key_is_found(
    tmp_path: Path,
) -> None:
    term = grants_only(tmp_path)
    term.environ = {"GEMINI_API_KEY": KEY}
    started = start_up(term.env())
    assert started.config.model.provider is Provider.GEMINI


def test_set_18_a_file_without_a_model_gives_one_notice_naming_the_file_and_the_line_to_add(
    tmp_path: Path,
) -> None:
    term = grants_only(tmp_path)
    start_up(term.env())
    notices = [line for line in term.err if "model" in line and "config.toml" in line]
    assert len(notices) == 1
    assert 'model = "openai:gpt-4.1-mini"' in notices[0]
    assert str(term.agentos / "config.toml") in notices[0]


def test_set_18_the_file_itself_still_reports_the_missing_model_in_plain_words(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_config("[files]\nallowed = []\n")
    shown = str(caught.value)
    assert 'model = "openai:gpt-4.1-mini"' in shown
    assert "Field required" not in shown
    term = grants_only(tmp_path)
    assert term.run("config", "validate") == 1
    printed = term.printed
    assert 'model = "openai:gpt-4.1-mini"' in printed
    assert str(term.agentos / "config.toml") in printed
    assert "Field required" not in printed


@pytest.mark.parametrize(
    ("text", "key", "words"),
    [
        ('model = "openai:g"\nmax_steps = "many"\n', "max_steps", "whole number"),
        ('model = "openai:g"\nbogus = 1\n', "bogus", "not a setting"),
    ],
)
def test_set_18_a_config_error_names_the_file_the_key_its_line_and_what_to_change(
    tmp_path: Path, text: str, key: str, words: str
) -> None:
    term = configured(tmp_path, text)
    assert term.run("config", "validate") == 1
    shown = "\n".join(term.err)
    assert str(term.agentos / "config.toml") in shown
    assert key in shown
    assert "line 2" in shown
    assert words in shown
    for raw in ("Input should", "Extra inputs", "Field required", "validation error"):
        assert raw not in shown


def test_set_18_starting_with_a_broken_file_names_the_file_not_a_validation_message(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, 'model = "openai:g"\nmax_steps = "many"\n')
    assert term.run("serve", "--foreground") == 2
    shown = "\n".join(term.err)
    assert str(term.agentos / "config.toml") in shown
    assert "max_steps" in shown
    assert "Input should" not in shown


# SET 20: doctor counts saved folder grants, and a broken file reaches the chat only in plain words


def test_set_20_doctor_does_not_report_a_missing_folder_grant_as_a_problem(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n')
    assert "problem: allowed folders" not in doctor_lines(term.env())
    grant(term.agentos, tmp_path)
    assert "problem: allowed folders" not in doctor_lines(term.env())


def test_set_20_a_config_error_in_the_chat_checks_is_one_plain_sentence(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:g"\nmax_steps = "many"\n')
    lines = "\n".join(doctor_lines(term.env()))
    assert "max_steps" in lines
    assert "line 2" in lines
    assert "Input should" not in lines


def test_set_18_a_file_without_a_model_and_with_another_problem_names_the_file_on_every_line(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    text = 'max_steps = "many"\nmax_output = "lots"\n'
    with pytest.raises(ConfigError) as caught:
        parse_home_config(home, text, lambda: ModelSpec(Provider.OPENAI, "gpt-4.1-mini"))
    lines = str(caught.value).splitlines()
    assert len(lines) >= 2
    assert all(line.startswith(f"{home / 'config.toml'}: ") for line in lines)


def test_set_18_a_file_that_is_not_valid_toml_is_reported_not_given_a_model(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    notices: list[str] = []
    with pytest.raises(ConfigError):
        parse_home_config(
            home, "this is = = not toml", lambda: ModelSpec(Provider.OPENAI, "x"), notices.append
        )
    assert notices == []


def test_set_18_a_file_without_a_model_and_a_key_for_another_provider_asks_nothing(
    tmp_path: Path,
) -> None:
    term = grants_only(tmp_path)
    term.environ = {"GEMINI_API_KEY": KEY}
    start_up(term.env())
    assert not any("Welcome" in line for line in term.err)
    assert term.answers == []
