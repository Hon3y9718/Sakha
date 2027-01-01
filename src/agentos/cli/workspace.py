"""The workspace: `~/AgentOS`, a folder AgentOS makes for the user's files and may always use."""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

from agentos.cli.home import HomeError, mark_workspace_created, read_config, write_config
from agentos.core.config import ConfigError, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.grants import Grant, refusal
from agentos.core.models import DEFAULT_MODEL
from agentos.core.settings import default_config_text
from agentos.store.grants import GrantError, GrantStore
from agentos.tools.folders import DIR_FLAGS

WORKSPACE_NAME = "AgentOS"
CHANNEL = "workspace"


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


def workspace_problem(user_home: Path, agentos_home: Path) -> str | None:
    """Why `~/AgentOS` cannot be the workspace, in one line; None if it may be (or is missing).

    It is never followed: a link, a file, or a folder inside or above the AgentOS home is refused.
    """
    path = user_home / WORKSPACE_NAME
    shown = escape_for_display(str(path))
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return None
    except OSError:
        return f"{shown} cannot be checked, so it is not used as the workspace"
    if stat.S_ISLNK(mode):
        return f"{shown} is a link, so it is not used as the workspace"
    if not stat.S_ISDIR(mode):
        return f"{shown} is not a folder, so it is not used as the workspace"
    try:
        os.close(os.open(path, DIR_FLAGS))
    except OSError:
        return f"{shown} cannot be opened, so it is not used as the workspace"
    why = refusal(
        _parts(os.path.realpath(path)),
        home=_parts(os.path.realpath(user_home)),
        agentos_home=_parts(os.path.realpath(agentos_home)),
    )
    return None if why is None else f"{shown} is not used as the workspace: {why}"


def ensure_workspace(
    store: GrantStore, home: Path, user_home: Path
) -> tuple[Grant | None, list[str]]:
    """Makes the workspace and grants it read and write, once; returns the new grant and notices.

    Nothing is asked. After the first time only the safety check runs, so a workspace the user
    removed with `agentos folders remove` stays removed.
    """
    problem = workspace_problem(user_home, home)
    if problem is not None:
        return None, [problem]
    try:
        text = read_config(home)
        if text is not None and parse_config(text).access.workspace_created:
            return None, []
        path = user_home / WORKSPACE_NAME
        with contextlib.suppress(FileExistsError):
            path.mkdir(mode=0o700)
        if (problem := workspace_problem(user_home, home)) is not None:
            return None, [problem]
        if text is None:
            write_config(home, default_config_text(DEFAULT_MODEL.provider))
        grant = store.add(path, "write", CHANNEL)
        mark_workspace_created(home)
    except (OSError, HomeError, GrantError, ConfigError) as error:
        return None, [f"The workspace could not be set up: {escape_for_display(str(error))}"]
    return grant, []
