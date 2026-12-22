"""Acceptance tests for the first-run setup (docs/PLAN.md, STA 3)."""

import stat
from pathlib import Path

import pytest

from agentos.cli.setup import SetupAborted, example_config, run_setup
from agentos.core.config import parse_config
from agentos.core.models import ModelSpec, Provider


class Console:
    """Scripted answers; remembers what was asked and said."""

    def __init__(self, *answers: str) -> None:
        self._answers = list(answers)
        self.asked: list[str] = []
        self.said: list[str] = []

    def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        return self._answers.pop(0)

    def say(self, text: str) -> None:
        self.said.append(text)


def setup(console: Console, home: Path) -> str:
    return run_setup(ask=console.ask, say=console.say, user_home=home)


def test_sta_3_the_answers_become_a_valid_config_and_the_folder_is_created_private(
    tmp_path: Path,
) -> None:
    text = setup(Console("openai", "gpt-test", ""), tmp_path)
    config = parse_config(text)
    assert config.model == ModelSpec(Provider.OPENAI, "gpt-test")
    assert config.mode == "production"
    assert config.files.allowed == ("~/agentos-work",)
    folder = tmp_path / "agentos-work"
    assert folder.is_dir()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_sta_3_every_provider_is_offered_numbered_ollama_included(tmp_path: Path) -> None:
    console = Console("1", "some-model", "")
    setup(console, tmp_path)
    for number, provider in enumerate(Provider, start=1):
        assert f"  {number}. {provider.value}" in console.said


@pytest.mark.parametrize(
    ("choice", "provider"),
    [("1", Provider.ANTHROPIC), ("OLLAMA", Provider.OLLAMA), (" gemini ", Provider.GEMINI)],
)
def test_sta_3_a_provider_is_chosen_by_number_or_name(
    choice: str, provider: Provider, tmp_path: Path
) -> None:
    config = parse_config(setup(Console(choice, "some-model", ""), tmp_path))
    assert config.model.provider is provider


def test_sta_3_a_model_name_that_does_not_parse_is_asked_for_again_up_to_three_times(
    tmp_path: Path,
) -> None:
    config = parse_config(setup(Console("openai", "", "has spaces", "gpt-ok", ""), tmp_path))
    assert config.model.model == "gpt-ok"
    fresh = tmp_path / "second"
    fresh.mkdir()
    with pytest.raises(SetupAborted):
        setup(Console("openai", "", "  ", ""), fresh)
    assert list(fresh.iterdir()) == []


def test_sta_3_three_wrong_provider_answers_abort_and_create_nothing(tmp_path: Path) -> None:
    with pytest.raises(SetupAborted):
        setup(Console("nope", "99", ""), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_sta_3_a_folder_may_be_given_as_a_home_relative_or_an_absolute_path(tmp_path: Path) -> None:
    mine = tmp_path / "elsewhere" / "files"
    config = parse_config(setup(Console("openai", "m", str(mine)), tmp_path))
    assert config.files.allowed == (str(mine),)
    assert mine.is_dir()
    config = parse_config(setup(Console("openai", "m", "~/notes"), tmp_path))
    assert config.files.allowed == ("~/notes",)
    assert (tmp_path / "notes").is_dir()


def test_sta_3_a_relative_path_or_a_file_is_refused_and_asked_again(tmp_path: Path) -> None:
    (tmp_path / "afile").write_text("x")
    console = Console("openai", "m", "relative/dir", str(tmp_path / "afile"), "")
    config = parse_config(setup(console, tmp_path))
    assert config.files.allowed == ("~/agentos-work",)
    assert any("full path" in line for line in console.said)
    assert any("is a file" in line for line in console.said)


def test_sta_3_an_existing_folder_is_used_as_it_is(tmp_path: Path) -> None:
    folder = tmp_path / "agentos-work"
    folder.mkdir(mode=0o755)
    (folder / "keep.txt").write_text("mine")
    setup(Console("openai", "m", ""), tmp_path)
    assert (folder / "keep.txt").read_text() == "mine"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o755


@pytest.mark.parametrize("folder", ['~/a "quoted" dir', "~/back\\slash", "~/café 日本"])
def test_sta_3_awkward_folder_names_survive_the_round_trip_into_toml(
    folder: str, tmp_path: Path
) -> None:
    config = parse_config(setup(Console("openai", "m", folder), tmp_path))
    assert config.files.allowed == (folder,)


def test_sta_3_a_folder_name_with_a_control_character_is_refused(tmp_path: Path) -> None:
    console = Console("openai", "m", "~/bad\nname", "")
    config = parse_config(setup(console, tmp_path))
    assert config.files.allowed == ("~/agentos-work",)


def test_sta_3_the_example_for_someone_who_cannot_be_asked_is_a_valid_config() -> None:
    text = example_config()
    config = parse_config(text)
    assert config.files.allowed
    assert "sk-" not in text
    assert "[files]" in text


def test_sta_3_the_whole_home_folder_alone_is_not_accepted_as_the_agents_folder(
    tmp_path: Path,
) -> None:
    console = Console("openai", "m", "~", "")
    config = parse_config(setup(console, tmp_path))
    assert config.files.allowed == ("~/agentos-work",)
