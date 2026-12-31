"""What every way of starting AgentOS shares: the home folder, the config and the key."""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from agentos.cli.home import (
    CONFIG_NAME,
    DATABASE_NAME,
    HomeError,
    parse_home_config,
    prepare_home,
    read_config,
    resolve_home,
)
from agentos.cli.keys import TRIES, add_key, choose_provider
from agentos.cli.logs import log_level
from agentos.cli.onboarding import (
    colour_on,
    done_line,
    no_terminal_steps,
    welcome_lines,
)
from agentos.cli.runtime import StartupError, find_key, key_name
from agentos.cli.secrets import Keychain, LayeredSecretStore, dotenv_path_for
from agentos.cli.settingsvc import SettingsService
from agentos.core.config import Config, default_secret_name
from agentos.core.models import DEFAULT_MODEL, SUGGESTED_MODELS, ModelSpec, Provider
from agentos.core.secrets import Redactor, Secret, SecretError
from agentos.core.settings import default_model
from agentos.core.time import SystemClock
from agentos.models.http import HttpTransport
from agentos.store.audit import SqliteAuditLog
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
    server_command: Sequence[str] | None = None  # what starts the background server; tests set it
    # Runs an outside program (`uv tool uninstall`) and gives its exit code; tests set it.
    run_program: Callable[[Sequence[str]], int] | None = None
    remote_transport: httpx.AsyncBaseTransport | None = None  # tests reach a server in-process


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


def _model_with_key(env: Env) -> ModelSpec:
    """The default model of the first provider whose key is found, else the built-in default."""
    store = secret_store(env, None)
    others = [p for p in Provider if p not in (DEFAULT_MODEL.provider, Provider.OLLAMA)]
    for provider in (DEFAULT_MODEL.provider, *others):
        try:
            store.lookup(default_secret_name(provider))
        except SecretError:
            continue
        return default_model(provider)
    return DEFAULT_MODEL


def load_config(
    home: Path, env: Env | None = None, notice: Callable[[str], None] | None = None
) -> Config:
    """The config in the home folder, or the built-in default when there is none.

    A file with no `model` line (one an older AgentOS wrote) loads on the default model of the
    provider whose key is found, and `notice` hears the line to add. Problems name the file.
    """
    text = read_config(home)
    if text is None:
        return Config.model_validate({"model": str(DEFAULT_MODEL)})
    return parse_home_config(
        home, text, (lambda: _model_with_key(env)) if env else lambda: DEFAULT_MODEL, notice
    )


def secret_store(env: Env, config: Config | None) -> LayeredSecretStore:
    dotenv = dotenv_path_for(config.mode, env.cwd) if config else None
    return LayeredSecretStore(
        environ=env.environ, dotenv=dotenv, keychain=env.keychain, warn=env.err
    )


@contextmanager
def settings_service(env: Env, home: Path) -> Generator[SettingsService]:
    """The shared settings service for this home, with its audit log open."""
    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        yield SettingsService(home, audit, secret_store(env, None), SystemClock())


def write_first_config(env: Env, home: Path, provider: Provider) -> None:
    """After a first key is saved with no config file, writes the default file for its provider."""
    if read_config(home) is not None:
        return
    try:
        with settings_service(env, home) as service:
            service.write_first_config(provider)
    except HomeError as error:
        env.err(f"The config file was not written: {error}")
    else:
        env.err(f"Wrote {home / CONFIG_NAME} with the default settings.")


def other_provider(env: Env, config: Config) -> Config:
    """Asks which provider to use instead; its suggested model replaces the config's model."""
    provider = choose_provider(
        env.ask,
        env.err,
        [p for p in Provider if p is not config.model.provider],
        "Which provider will you use instead?",
        "Which provider? (number or name, q to quit): ",
    )
    if provider is None:
        raise StartupError("no key was added")
    return config.model_copy(update={"model": ModelSpec(provider, SUGGESTED_MODELS[provider][0])})


def start_up(env: Env) -> Startup:
    """Prepares the home folder, reads the config and finds the key.

    With no config it starts on the built-in default model. If the key is missing and there is a
    terminal, the user adds it or picks another provider. Raises `StartupError`, `HomeError` or
    `ConfigError` saying what is wrong.
    """
    level = log_level(env.environ)
    home = open_home(env)
    config = load_config(home, env, env.err)
    store = secret_store(env, config)
    colour = colour_on(env.environ, env.interactive)
    welcomed = saved_here = False
    for _ in range(TRIES):
        try:
            found = find_key(config, store)
            break
        except StartupError as error:
            if not env.interactive:
                raise StartupError(
                    no_terminal_steps(
                        str(error),
                        config.model.provider,
                        config.model,
                        key_name(config) or "",
                    )
                ) from None
        if not welcomed:
            welcomed = True
            for line in welcome_lines(config.model, colour=colour):
                env.err(line)
        saved = add_key(
            store,
            config.secrets,
            ask=env.ask,
            ask_secret=env.ask_secret,
            say=env.err,
            interactive=True,
            provider=config.model.provider,
            model=config.model,
            may_skip=True,
            colour=colour,
        )
        if saved is not None:
            saved_here = True
            write_first_config(env, home, config.model.provider)
        try:
            found = find_key(config, store)
            break
        except StartupError:
            config = other_provider(env, config)
            if config.model.provider is Provider.OLLAMA:
                write_first_config(env, home, Provider.OLLAMA)
    else:
        raise StartupError("no key was added")
    if found is None:
        return Startup(config, home, None, None, level)
    env.err(f"using {key_name(config)} from {found[1]}")
    if saved_here:
        env.err(done_line(config.model, colour=colour))
    return Startup(config, home, found[0], found[1], level)
