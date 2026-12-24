"""`agentos config show`, `path` and `validate`. They only read: nothing is created or changed."""

from __future__ import annotations

from agentos.cli.home import CONFIG_NAME, read_config, resolve_home
from agentos.cli.logs import LEVEL_VARIABLE, log_level
from agentos.cli.startup import Env
from agentos.core.config import ConfigError, list_settings, parse_config
from agentos.core.escape import escape_for_display

HOME_VARIABLE = "AGENTOS_HOME"


def config_path(env: Env) -> int:
    """Prints where the config file is (or would be)."""
    env.out(escape_for_display(str(resolve_home(env.environ, env.user_home) / CONFIG_NAME)))
    return 0


def config_validate(env: Env) -> int:
    """Checks the file; each problem is printed with its line. Exit 0 if it is fine, else 1."""
    text = read_config(resolve_home(env.environ, env.user_home))
    if text is None:
        env.out("no config file: the defaults apply")
        return 0
    try:
        parse_config(text)
    except ConfigError as error:
        for problem in str(error).splitlines():
            env.err(escape_for_display(problem))
        return 1
    env.out("the config file is valid")
    return 0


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
