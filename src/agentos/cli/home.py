"""The AgentOS folder: where it is, who may read it, and the files in it."""

from __future__ import annotations

import os
import stat
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path
from tomllib import TOMLDecodeError

from tomlkit.exceptions import TOMLKitError

from agentos.core.config import Config, ConfigError, parse_config
from agentos.core.models import DEFAULT_MODEL, ModelSpec, Provider
from agentos.core.settings import default_config_text
from agentos.store.configfile import ConfigFileError, replace_config, with_item, with_value
from agentos.tools.folders import folder_refusal

CONFIG_NAME = "config.toml"
DATABASE_NAME = "agentos.db"


class HomeError(Exception):
    """The AgentOS folder cannot be used. The message says why and names the path."""


def resolve_home(environ: Mapping[str, str], user_home: Path) -> Path:
    """`$AGENTOS_HOME` if set, else `.agentos` in the user's home folder."""
    chosen = environ.get("AGENTOS_HOME")
    return Path(chosen).expanduser() if chosen else user_home / ".agentos"


def prepare_home(home: Path) -> list[str]:
    """Creates the folder (private to the user) if it is missing; returns warnings.

    A warning names anything that other users can read: the folder, the config or the database.
    """
    try:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as error:
        raise HomeError(f"cannot create {home}: {error.strerror}") from None
    if not home.is_dir():
        raise HomeError(f"{home} is not a folder")
    warnings: list[str] = []
    for path in (home, home / CONFIG_NAME, home / DATABASE_NAME):
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            continue
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            fix = "700" if path == home else "600"
            warnings.append(f"{path} can be read by other users: run chmod {fix} on it")
    return warnings


def read_config(home: Path) -> str | None:
    """The text of the config file, or None if there is none."""
    try:
        return (home / CONFIG_NAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise HomeError(f"cannot read {home / CONFIG_NAME}: {type(error).__name__}") from None


def starting_config(home: Path, provider: Provider = DEFAULT_MODEL.provider) -> str:
    """The config text, or the full default file for `provider` when there is none.

    Every writer builds on this, so a file AgentOS creates is always complete.
    """
    text = read_config(home)
    return default_config_text(provider) if text is None else text


def parse_home_config(
    home: Path,
    text: str,
    fallback: Callable[[], ModelSpec] | None = None,
    notice: Callable[[str], None] | None = None,
) -> Config:
    """Parses the config; every problem line names the file.

    A file with no `model` line loads with the model `fallback` gives (and says so once through
    `notice`); without a `fallback` the missing line is reported like any other problem.
    """
    path = home / CONFIG_NAME
    try:
        return parse_config(text)
    except ConfigError as error:
        if fallback is None or not _lacks_model(text):
            raise ConfigError(_named(path, error)) from None
        spec = fallback()
        line = f'model = "{spec}"'
        try:
            config = parse_config(f"{line}\n{text}")
        except ConfigError:
            raise ConfigError(_named(path, error)) from None
    if notice is not None:
        notice(f"{path} has no model line, so {spec} is used. To choose one, add: {line}")
    return config


def _lacks_model(text: str) -> bool:
    try:
        return "model" not in tomllib.loads(text)
    except TOMLDecodeError:
        return False


def _named(path: Path, error: ConfigError) -> str:
    return "\n".join(f"{path}: {line}" for line in str(error).splitlines())


def write_config(home: Path, text: str) -> None:
    """Writes a new config file readable only by the user; never replaces an existing one."""
    path = home / CONFIG_NAME
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise HomeError(f"{path} already exists and was not changed") from None
    except OSError as error:
        raise HomeError(f"cannot write {path}: {error.strerror}") from None
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(text)


def add_allowed_domain(home: Path, pattern: str) -> bool:
    """Adds an exact address to `[shell] allowed_domains`; False if it was already there.

    The rest of the file stays as it was, comments included. The result is checked before it is
    written; if anything is wrong the file is left alone and `HomeError` says why.
    """
    if "*" in pattern:
        raise HomeError("only an exact address can be added, never a pattern")
    return _add_to_list(home, ("shell", "allowed_domains"), pattern)


def add_connector_host(home: Path, connector: str, host: str) -> bool:
    """Adds an exact host to `[connectors.mcp.NAME] hosts`; False if it was already there.

    Written like `add_allowed_domain`; a connector the config does not describe is refused.
    """
    if "*" in host:
        raise HomeError("only an exact address can be added, never a pattern")
    return _add_to_list(home, ("connectors", "mcp", connector, "hosts"), host)


def add_trusted_command(home: Path, rule: str) -> bool:
    """Adds a command rule to `[shell] trusted`; False if it was already there.

    Written like `add_allowed_domain`: a rule the config would refuse leaves the file alone.
    """
    return _add_to_list(home, ("shell", "trusted"), rule)


def add_allowed_folder(home: Path, folder: str) -> bool:
    """Adds a folder to `[files] allowed`; False if it was already there.

    Written like `add_trusted_command`: a folder the config would refuse leaves the file alone,
    and so does one that may never be allowed (the root, system folders, keys, AgentOS's own).
    """
    try:
        why = folder_refusal(
            Path(os.path.expanduser(folder)), user_home=Path.home(), agentos_home=home
        )
    except ValueError:
        raise HomeError(f"{folder!r} is not a usable folder") from None
    if why is not None:
        raise HomeError(f"{folder} cannot be allowed: {why}")
    return _add_to_list(home, ("files", "allowed"), folder)


def _add_to_list(home: Path, path_in_file: tuple[str, ...], value: str) -> bool:
    path = home / CONFIG_NAME
    text = starting_config(home)
    try:
        changed = with_item(text, path_in_file, value)
        if changed is None:
            return False
        parse_home_config(home, changed, lambda: DEFAULT_MODEL)
    except TOMLDecodeError, TOMLKitError, ConfigError, AttributeError, TypeError:
        raise HomeError(f"{path} was left as it was: the change cannot be made safely") from None
    _replace(home, text, changed, path_in_file)
    return True


def set_default_model(home: Path, spec: ModelSpec) -> None:
    """Writes `model` into the config, creating the file if there is none.

    The rest of the file stays as it was, comments included. The result is checked before it is
    written; if anything is wrong the file is left alone and `HomeError` says why.
    """
    _set_value(home, ("model",), str(spec), spec.provider)


def mark_workspace_created(home: Path) -> None:
    """Records in `[access]` that the workspace was set up, written like `set_default_model`."""
    _set_value(home, ("access", "workspace_created"), True)


def mark_defaults_applied(home: Path, applied: bool = True) -> None:
    """Records in `[access]` whether the default read folders were granted."""
    _set_value(home, ("access", "defaults_applied"), applied)


def _set_value(
    home: Path, key: tuple[str, ...], value: object, provider: Provider = DEFAULT_MODEL.provider
) -> None:
    path = home / CONFIG_NAME
    text = starting_config(home, provider)
    try:
        changed = with_value(text, key, value)
        parse_config(changed)
    except TOMLDecodeError, TOMLKitError, ConfigError, AttributeError, TypeError:
        raise HomeError(f"{path} was left as it was: the change cannot be made safely") from None
    _replace(home, text, changed, key)


def _replace(home: Path, old: str, new: str, changed: tuple[str, ...]) -> None:
    """Writes `new` as the config file, private to the user, all or nothing."""
    path = home / CONFIG_NAME
    try:
        replace_config(path, old, new, changed)
    except ConfigFileError:
        raise HomeError(f"{path} was left as it was: the change cannot be made safely") from None
    except OSError as error:
        raise HomeError(f"cannot write {path}: {error.strerror}") from None
