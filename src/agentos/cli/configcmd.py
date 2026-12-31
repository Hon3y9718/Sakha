"""`agentos config show`, `path` and `validate` only read. `set` changes one plain setting."""

from __future__ import annotations

from agentos.cli.home import (
    CONFIG_NAME,
    HomeError,
    parse_home_config,
    read_config,
    resolve_home,
    set_default_model,
)
from agentos.cli.logs import LEVEL_VARIABLE, log_level
from agentos.cli.settingsvc import SettingsError
from agentos.cli.startup import Env, open_home, settings_service
from agentos.cli.usage import UsageError
from agentos.core.audit import Actor, AuditError
from agentos.core.config import Config, ConfigError, list_settings, show_value
from agentos.core.escape import escape_for_display
from agentos.core.models import ModelSpec
from agentos.core.pricing import SpendMeter
from agentos.core.settings import SettingError, default_model, entry, parse_value, settable_names
from agentos.core.time import SystemClock

HOME_VARIABLE = "AGENTOS_HOME"

_BY_HAND = "it decides what may run or be reached, so change it by hand in the config file"
# What touches permissions, secrets or where code runs, and how that is changed instead.
_REFUSED = {
    "grants": "folder grants change only when you answer the folder question or use /folders",
    "files.allowed": "allowed folders change with agentos folders or the folder question in chat",
    "shell.trusted": "trusted commands change only when you answer the trust question in chat",
    "shell.allowed_domains": "allowed domains change only when you answer the domain question",
    "shell.read_only": _BY_HAND,
    "shell.path": _BY_HAND,
    "shell.enabled": _BY_HAND,
    "policy": _BY_HAND,
    "secrets": "keys are stored with agentos keys; the file holds only their names",
    "connectors": "connectors change only when you answer the questions about connectors",
    "orders.enabled": "orders are paused and resumed with agentos orders",
    "server.listen": _BY_HAND,
    "mode": _BY_HAND,
}


def _console_setting(name: str) -> bool:
    """Whether `name` is a console-only setting this command may change."""
    try:
        found = entry(name)
    except SettingError:
        return False
    return found.console_only and not found.read_only


def config_path(env: Env) -> int:
    """Prints where the config file is (or would be)."""
    env.out(escape_for_display(str(resolve_home(env.environ, env.user_home) / CONFIG_NAME)))
    return 0


def config_validate(env: Env) -> int:
    """Checks the file; each problem is printed with its line. Exit 0 if it is fine, else 1."""
    home = resolve_home(env.environ, env.user_home)
    text = read_config(home)
    if text is None:
        env.out("no config file: the defaults apply")
        return 0
    try:
        config = parse_home_config(home, text)
    except ConfigError as error:
        for problem in str(error).splitlines():
            env.err(escape_for_display(problem))
        return 1
    if (problem := price_problem(config)) is not None:
        env.err(escape_for_display(problem))
        return 1
    env.out("the config file is valid")
    return 0


def price_problem(config: Config) -> str | None:
    """The meter's reason when a dollar limit is set and the configured model has no price."""
    limit = config.server.daily_spend_limit_usd
    if limit is None or config.model in config.prices:
        return None
    return SpendMeter(config.prices, limit, SystemClock()).check(config.model)


def config_show(env: Env) -> int:
    """Prints every setting with its value and where the value came from."""
    home = resolve_home(env.environ, env.user_home)
    try:
        settings = list_settings(read_config(home))
    except ConfigError as error:
        env.err(escape_for_display(str(error)))
        return 1
    rows = [(s.name, s.value, s.source) for s in settings]
    log_level(env.environ)  # raises with the variable's name if it is wrong
    rows.append(("home", str(home), _source(env, HOME_VARIABLE)))
    rows.append(("log_level", _level_name(env), _source(env, LEVEL_VARIABLE)))
    for name, value, source in rows:
        env.out(escape_for_display(f"{name} = {value}  ({source})"))
    return 0


def _source(env: Env, variable: str) -> str:
    return "environment" if env.environ.get(variable, "").strip() else "default"


def _level_name(env: Env) -> str:
    return env.environ.get(LEVEL_VARIABLE, "").strip().lower() or "info"


def config_set(env: Env, words: list[str]) -> int:
    """Changes one plain setting through the settings service; exit 0 if it was changed.

    A wrong number of words, or a name that is no setting, raises `UsageError`.
    """
    if len(words) != 2:
        raise UsageError("config", "config set takes a NAME and a VALUE")
    name, text = words
    shown = escape_for_display(name)
    for refused, how in _REFUSED.items():
        if name == refused or name.startswith(refused + "."):
            env.err(f"{shown} cannot be set here: {how}")
            return 2
    if name not in settable_names() and not _console_setting(name):
        raise UsageError("config", f"{name} is not a setting that can be set here")
    try:
        value = parse_value(name, text)
    except SettingError as error:
        if str(error).startswith(f"{name}: "):
            env.err(f"{shown} was not changed:")
            env.err(escape_for_display(str(error)))
        else:
            env.err(f"{shown} was not changed: the value is not a number or text the setting takes")
        return 2
    home = open_home(env)
    try:
        with settings_service(env, home) as service:
            if name == "model" and read_config(home) is None:
                assert isinstance(value, ModelSpec)
                set_default_model(home, default_model(value.provider))
            service.set(_CONSOLE, name, text)
    except AuditError:
        env.err("the change could not be recorded, so it was not made")
        return 1
    except HomeError as error:
        env.err(f"{shown} was not changed: {escape_for_display(str(error))}")
        return 1
    except SettingsError as error:
        return _refused_set(env, shown, str(error))
    where = escape_for_display(str(home / CONFIG_NAME))
    env.out(f"{shown} = {escape_for_display(show_value(value))} in {where}")
    return 0


def _refused_set(env: Env, shown: str, message: str) -> int:
    """Says why a change was refused or failed; 1 when the file or the record failed, else 2."""
    failed = "the change was not made: "
    if message.startswith(failed):
        env.err(f"{shown} was not changed: {escape_for_display(message.removeprefix(failed))}")
        return 1
    env.err(escape_for_display(message))
    return 1 if "recorded" in message else 2


_CONSOLE = Actor("user", "cli")


def config_diff(env: Env) -> int:
    """Prints each setting that is not at its default; nothing when none differs."""
    home = resolve_home(env.environ, env.user_home)
    if read_config(home) is None:
        return 0
    try:
        with settings_service(env, home) as service:
            rows = service.diff(_CONSOLE)
    except SettingsError as error:
        env.err(escape_for_display(str(error)))
        return 1
    for name, value, default in rows:
        env.out(escape_for_display(f"{name} = {value}  (default {default})"))
    return 0


def config_reset(env: Env, name: str) -> int:
    """Puts one plain setting back to its default after a [y/N] question (needs a terminal)."""
    shown = escape_for_display(name)
    if not env.interactive:
        env.err(f"config reset asks first and there is no terminal, so {shown} was not changed")
        return 2
    home = open_home(env)
    try:
        with settings_service(env, home) as service:
            try:
                entry(name)
            except SettingError:
                raise UsageError("config", f"{name} is not a setting") from None
            if env.ask(f"Put {shown} back to its default? [y/N]: ").strip().lower() not in (
                "y",
                "yes",
            ):
                env.err(f"{shown} was not changed")
                return 1
            applies_now = service.reset(_CONSOLE, name)
    except SettingsError as error:
        env.err(escape_for_display(str(error)))
        return 2
    env.out(f"{shown} is back to its default" + ("" if applies_now else " (after a restart)"))
    return 0
