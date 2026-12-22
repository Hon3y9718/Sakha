"""First-run setup: a few plain-text questions that write the first config."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from pathlib import Path

import tomli_w

from agentos.cli.keys import TRIES, choose_provider
from agentos.core.config import ConfigError, parse_config
from agentos.core.models import ModelSpec, ModelSpecError, Provider

DEFAULT_FOLDER = "~/agentos-work"


class SetupAborted(Exception):
    """The user gave no usable answer, so nothing was written."""


def _config(model: str, folder: str) -> str:
    return tomli_w.dumps({"model": model, "mode": "production", "files": {"allowed": [folder]}})


def example_config() -> str:
    """A small valid config to show someone who cannot be asked."""
    return _config("anthropic:claude-sonnet-5-5", DEFAULT_FOLDER)


def _ask_model(provider: Provider, ask: Callable[[str], str], say: Callable[[str], None]) -> str:
    for _ in range(TRIES):
        name = ask(f"Which {provider.value} model? (the name your provider gives it): ").strip()
        try:
            ModelSpec.parse(f"{provider.value}:{name}")
        except ModelSpecError:
            say("That is not a usable model name.")
        else:
            return name
    raise SetupAborted("no usable model name was given")


def _ask_folder(ask: Callable[[str], str], say: Callable[[str], None], user_home: Path) -> str:
    for _ in range(TRIES):
        text = ask(f"Folder the agent may use [{DEFAULT_FOLDER}]: ").strip() or DEFAULT_FOLDER
        if any(unicodedata.category(char) == "Cc" for char in text):
            say("A folder name cannot hold control characters.")
        elif not text.startswith(("~/", "/")):
            say("Use ~/... or a full path (starting with /).")
        else:
            path = user_home / text[2:] if text.startswith("~") else Path(text)
            try:
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
            except FileExistsError:
                say(f"{text} is a file, not a folder.")
            except OSError as error:
                say(f"Cannot create {text}: {error.strerror}")
            else:
                return text
    raise SetupAborted("no usable folder was given")


def run_setup(*, ask: Callable[[str], str], say: Callable[[str], None], user_home: Path) -> str:
    """Asks for a provider, a model and a folder, creates the folder, returns the config text."""
    provider = choose_provider(
        ask,
        say,
        list(Provider),
        "Which provider will you use?",
        "Which provider? (number or name): ",
    )
    if provider is None:
        raise SetupAborted("no provider was chosen")
    model = _ask_model(provider, ask, say)
    folder = _ask_folder(ask, say, user_home)
    text = _config(f"{provider.value}:{model}", folder)
    try:
        parse_config(text)
    except ConfigError:  # a bug, never the user's fault: say so and write nothing
        raise SetupAborted("the answers did not make a valid config") from None
    return text
