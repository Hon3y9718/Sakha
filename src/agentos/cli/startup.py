"""What every way of starting AgentOS shares: the home folder, the config and the key."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from agentos.cli.home import (
    CONFIG_NAME,
    prepare_home,
    read_config,
    resolve_home,
    write_config,
)
from agentos.cli.keys import add_key
from agentos.cli.logs import log_level
from agentos.cli.runtime import StartupError, find_key, key_name
from agentos.cli.secrets import Keychain, LayeredSecretStore, dotenv_path_for
from agentos.cli.setup import example_config, run_setup
from agentos.core.config import Config, parse_config
from agentos.core.secrets import Secret
from agentos.models.http import HttpTransport
from agentos.tools.writes import Trash


@dataclass(frozen=True, slots=True)
class Env:
    """Everything the command touches outside itself, so tests can stand in for it."""

    environ: Mapping[str, str]
    user_home: Path
    cwd: Path
    interactive: bool
    ask: Callable[[str], str]
    ask_secret: Callable[[str], str]
    read_stdin: Callable[[], str]
    out: Callable[[str], None]
    err: Callable[[str], None]
    keychain: Keychain
    transport: HttpTransport
    trash: Trash
    runner_command: Sequence[str] | None = None


@dataclass(frozen=True, slots=True)
class Startup:
    """The config and key a start found, and the folder they came from."""

    config: Config
    home: Path
    key: Secret | None
    key_source: str | None
    log_level: int


def open_home(env: Env) -> Path:
    home = resolve_home(env.environ, env.user_home)
    for warning in prepare_home(home):
        env.err(warning)
    return home


def load_config(env: Env, home: Path) -> Config:
    text = read_config(home)
    if text is None:
        if not env.interactive:
            raise StartupError(
                f"there is no {home / CONFIG_NAME}. Create it, for example:\n{example_config()}"
            )
        env.err("No config yet, so a few questions first.")
        text = run_setup(ask=env.ask, say=env.err, user_home=env.user_home)
        write_config(home, text)
        env.err(f"Saved {home / CONFIG_NAME}.")
    return parse_config(text)


def secret_store(env: Env, config: Config | None) -> LayeredSecretStore:
    dotenv = dotenv_path_for(config.mode, env.cwd) if config else None
    return LayeredSecretStore(
        environ=env.environ, dotenv=dotenv, keychain=env.keychain, warn=env.err
    )


def start_up(env: Env) -> Startup:
    """Prepares the home folder, reads or creates the config and finds the key.

    Raises `StartupError`, `HomeError`, `ConfigError` or `SetupAborted` saying what is wrong.
    """
    level = log_level(env.environ)
    home = open_home(env)
    config = load_config(env, home)
    store = secret_store(env, config)
    try:
        found = find_key(config, store)
    except StartupError:
        if not env.interactive:
            raise
        add_key(
            store,
            config.secrets,
            ask=env.ask,
            ask_secret=env.ask_secret,
            say=env.err,
            interactive=True,
            provider=config.model.provider,
        )
        found = find_key(config, store)
    if found is None:
        return Startup(config, home, None, None, level)
    env.err(f"using {key_name(config)} from {found[1]}")
    return Startup(config, home, found[0], found[1], level)
