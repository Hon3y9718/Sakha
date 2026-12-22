"""The AgentOS folder: where it is, who may read it, and the files in it."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from pathlib import Path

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
