"""`agentos config show`, `path` and `validate` only read. `set` changes one plain setting."""

from __future__ import annotations

import tomllib
import uuid
from contextlib import closing

from agentos.cli.home import CONFIG_NAME, DATABASE_NAME, read_config, resolve_home
from agentos.cli.logs import LEVEL_VARIABLE, log_level
from agentos.cli.settingsvc import SettingsError
from agentos.cli.startup import Env, open_home, settings_service
from agentos.cli.usage import UsageError
from agentos.core.audit import Actor, AuditError, AuditEvent, Outcome
from agentos.core.config import ConfigError, list_settings, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.settings import SettingError, entry
from agentos.core.time import SystemClock
from agentos.store.audit import SqliteAuditLog
from agentos.store.configfile import replace_config, with_value

HOME_VARIABLE = "AGENTOS_HOME"

# The plain settings `config set` may change: none decides what may run, be read or be reached.
SETTABLE = (
    "model",
    "max_steps",
    "max_output_tokens",
    "files.max_read_bytes",
    "shell.timeout_secs",
    "shell.domain_approval_timeout_secs",
    "shell.output_cap_bytes",
    "server.port",
    "server.daily_spend_limit_usd",
    "server.max_running_tasks",
    "server.approval_timeout_secs",
    "orders.catch_up_minutes",
    "orders.min_interval_minutes",
    "orders.max_parallel",
    "orders.daily_token_budget",
    "orders.approval_wait_minutes",
    "skills.catalogue_chars",
    "skills.description_chars",
    "skills.warn_above",
)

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


def config_set(env: Env, words: list[str]) -> int:
    """Changes one plain setting, with the checks the file gets; exit 0 if it was changed.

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
    if name not in SETTABLE:
        raise UsageError("config", f"{name} is not a setting that can be set here")
    try:
        value = _parse_value(name, text)
    except ValueError:
        env.err(f"{shown} was not changed: the value is not a number or text the setting takes")
        return 2
    home = open_home(env)
    old = read_config(home)
    path = tuple(name.split("."))
    try:
        if old is not None:
            parse_config(old)
        new = with_value(old or "", path, value)
        parse_config(new)
    except ConfigError as error:
        env.err(f"{shown} was not changed:")
        for problem in str(error).splitlines():
            env.err(escape_for_display(problem))
        return 2

    detail: JsonObject = {"setting": name, "to": str(value)}
    try:
        with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
            _record(audit, "config_change_requested", "ok", detail)
            try:
                replace_config(home / CONFIG_NAME, old or "", new, path)
            except OSError as error:
                reason = escape_for_display(error.strerror or str(error))
                _record(audit, "config_changed", "error", {**detail, "reason": reason})
                env.err(f"{shown} was not changed: {reason}")
                return 1
            _record(audit, "config_changed", "ok", detail)
    except AuditError:
        env.err("the change could not be recorded, so it was not made")
        return 1
    where = escape_for_display(str(home / CONFIG_NAME))
    env.out(f"{shown} = {escape_for_display(str(value))} in {where}")
    return 0


def _record(audit: SqliteAuditLog, kind: str, outcome: Outcome, detail: JsonObject) -> None:
    audit.append(
        AuditEvent(
            id=uuid.uuid7(),
            at=SystemClock().now(),
            user=UserId.local(),
            task=None,
            actor=Actor("user", "cli"),
            kind=kind,
            outcome=outcome,
            detail=detail,
        )
    )


def _parse_value(name: str, text: str) -> object:
    """The number the text spells (the model is plain text); `ValueError` for anything else."""
    if name == "model":
        return text
    found = tomllib.loads(f"value = {text}")
    value = found.get("value")
    if len(found) != 1 or isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError
    return value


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
