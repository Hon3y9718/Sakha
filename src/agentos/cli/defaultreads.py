"""The default read folders: Desktop, Documents and the like, granted read-only once."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from agentos.cli.home import HomeError, mark_defaults_applied, read_config
from agentos.core.config import ConfigError, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.grants import Grant, fold
from agentos.store.grants import GrantError, GrantStore
from agentos.tools.folders import HOME_REFUSED

CHANNEL = "default"
# Folder name, and the key Linux desktops use for it in ~/.config/user-dirs.dirs.
_PLACES = (
    ("Desktop", "DESKTOP"),
    ("Documents", "DOCUMENTS"),
    ("Downloads", "DOWNLOAD"),
    ("Pictures", "PICTURES"),
    ("Movies", "VIDEOS"),
    ("Music", "MUSIC"),
    ("Public", "PUBLICSHARE"),
)
_XDG_LINE = re.compile(r'^XDG_(\w+)_DIR="\$HOME/([^"]+)"\s*$')


def default_places(user_home: Path) -> list[Path]:
    """The default folders that exist as real folders (never a link), none of them created."""
    renamed: dict[str, str] = {}
    try:
        lines = (user_home / ".config" / "user-dirs.dirs").read_text(encoding="utf-8").splitlines()
    except OSError, UnicodeError:
        lines = []
    for line in lines:
        if match := _XDG_LINE.match(line):
            renamed[match[1]] = match[2]
    places: list[Path] = []
    for name, key in _PLACES:
        path = user_home / renamed.get(key, name)
        if ".." in path.parts or _refused_place(path, user_home):
            continue
        try:
            if stat.S_ISDIR(os.lstat(path).st_mode):
                places.append(path)
        except OSError:
            continue
    return places


def _refused_place(path: Path, user_home: Path) -> bool:
    """Whether the folder, once links are followed, is a place the server home also refuses."""
    real = fold(Path(os.path.realpath(path)).parts)
    home = fold(Path(os.path.realpath(user_home)).parts)
    below = real[len(home) :]
    return real[: len(home)] == home and any(
        below[: len(place)] == fold(place) for place in HOME_REFUSED
    )


def default_reads_off(home: Path) -> bool:
    """Whether config.toml turns the default read folders off."""
    try:
        text = read_config(home)
        return text is not None and not parse_config(text).access.default_reads
    except OSError, HomeError, ConfigError:
        return False


def apply_default_reads(
    store: GrantStore, home: Path, user_home: Path
) -> tuple[list[Grant], list[str]]:
    """Grants read on the default folders once; returns the new grants and the problems.

    A folder that is already granted, in any way, is left as it is.
    """
    try:
        text = read_config(home)
        access = parse_config(text).access if text is not None else None
        if access is not None and not access.default_reads:
            return [], []
        if access is not None and access.defaults_applied:
            return [], []
        known = {grant.path for grant in store.load()[0]}
        added: list[Grant] = []
        for path in default_places(user_home):
            if os.path.realpath(path) in known:
                continue
            try:
                added.append(store.add(path, "read", CHANNEL))
            except GrantError:
                continue  # a refused folder is already audited
        if added:
            mark_defaults_applied(home)
    except (OSError, HomeError, ConfigError) as error:
        return [], [f"The default folders could not be set up: {escape_for_display(str(error))}"]
    return added, []


def reset_default_reads(
    store: GrantStore, home: Path, user_home: Path
) -> tuple[list[Grant], list[str]]:
    """Offers the defaults again: clears the mark, then grants the ones that are missing."""
    try:
        mark_defaults_applied(home, False)
    except (OSError, HomeError) as error:
        return [], [f"The default folders could not be reset: {escape_for_display(str(error))}"]
    return apply_default_reads(store, home, user_home)


def default_notice(grants: list[Grant]) -> list[str]:
    """The one start notice naming the folders granted by default; none if there are none."""
    if not grants:
        return []
    shown = ", ".join(escape_for_display(grant.path) for grant in grants)
    return [
        f"Read access was granted by default on {shown}. "
        "Remove one with `agentos folders remove PATH`."
    ]
