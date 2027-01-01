"""Moving a user's data from the old product name. The only place the old names remain."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Protocol

OLD_HOME_NAME = ".agentos"
OLD_VARIABLE_PREFIX = "AGENTOS_"
NEW_VARIABLE_PREFIX = "SAKHA_"
OLD_KEYCHAIN_SERVICE = "agentos"
OLD_COMMAND = "agentos"
OLD_STOP_COMMAND = "agentos stop"
OLD_PID_NAME = "server.pid"
OLD_QUARANTINE_NAME = ".agentos-quarantine"  # user files put aside by the old build
OLD_REMOTE_SERVICE = "agentos-remote"

_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")


class Keychain(Protocol):
    """The part of the system keychain the move uses."""

    def get_password(self, service: str, username: str, /) -> str | None: ...

    def set_password(self, service: str, username: str, password: str, /) -> None: ...

    def delete_password(self, service: str, username: str, /) -> None: ...


def _safe(text: object) -> str:
    """Text for a terminal: control and hiding characters become \\u escapes."""
    return _UNSAFE.sub(lambda m: f"\\u{ord(m.group()):04x}", str(text))


class HomeOutcome(Enum):
    NOTHING = auto()
    MOVED = auto()
    DECLINED = auto()
    BOTH_EXIST = auto()
    REFUSED_LINK = auto()
    FAILED = auto()


@dataclass(frozen=True)
class HomeResult:
    outcome: HomeOutcome
    message: str | None = None  # one sentence for the user, when there is something to say


def migrate_home(old_home: Path, new_home: Path, ask: Callable[[str], bool]) -> HomeResult:
    """Renames the old home folder to the new one, only after the user says yes."""
    if not os.path.lexists(old_home):
        return HomeResult(HomeOutcome.NOTHING)
    if os.path.lexists(new_home):
        return HomeResult(
            HomeOutcome.BOTH_EXIST,
            f"Both {_safe(old_home)} and {_safe(new_home)} exist, so nothing was moved.",
        )
    if old_home.is_symlink():
        return HomeResult(
            HomeOutcome.REFUSED_LINK,
            f"{_safe(old_home)} is a link, so it was not moved.",
        )
    if not old_home.is_dir():
        return HomeResult(HomeOutcome.NOTHING)
    if not ask(f"Move your data from {_safe(old_home)} to {_safe(new_home)}?"):
        return HomeResult(HomeOutcome.DECLINED)
    try:
        os.rename(old_home, new_home)
    except OSError as error:
        return HomeResult(
            HomeOutcome.FAILED,
            f"Could not move {_safe(old_home)} to {_safe(new_home)}: {_safe(error.strerror)}."
            " The old folder is untouched.",
        )
    return HomeResult(HomeOutcome.MOVED, f"Moved {_safe(old_home)} to {_safe(new_home)}.")


class KeychainOutcome(Enum):
    NOTHING = auto()
    DECLINED = auto()
    COPIED = auto()
    MOVED = auto()
    FAILED = auto()


@dataclass(frozen=True)
class KeychainResult:
    outcome: KeychainOutcome
    messages: tuple[str, ...] = ()  # entry names only, never a value


def migrate_keychain(
    keychain: Keychain,
    old_service: str,
    new_service: str,
    names: Iterable[str],
    ask: Callable[[str], bool],
) -> KeychainResult:
    """Copies keychain entries to the new service, then (second yes) deletes the old ones."""
    found: dict[str, str] = {}
    for name in names:
        try:
            value = keychain.get_password(old_service, name)
        except Exception:  # noqa: BLE001 - the backend's text may hold anything
            return KeychainResult(
                KeychainOutcome.FAILED, (f"{_safe(name)}: the old entry could not be read.",)
            )
        if value is not None:
            found[name] = value
    if not found:
        return KeychainResult(KeychainOutcome.NOTHING)
    listed = ", ".join(_safe(name) for name in found)
    if not ask(f"Copy these saved keys to the new keychain name: {listed}?"):
        return KeychainResult(KeychainOutcome.DECLINED)
    for name, value in found.items():
        try:
            keychain.set_password(new_service, name, value)
            same = keychain.get_password(new_service, name) == value
        except Exception:  # noqa: BLE001 - the backend's text may hold the value
            same = False
        if not same:
            return KeychainResult(
                KeychainOutcome.FAILED,
                (f"{_safe(name)}: the copy failed or did not read back; old entries kept.",),
            )
    if not ask(f"Copied. Delete the old entries ({listed}) from the old keychain name?"):
        return KeychainResult(KeychainOutcome.COPIED)
    failed: list[str] = []
    for name in found:
        try:
            keychain.delete_password(old_service, name)
        except Exception:  # noqa: BLE001 - the backend's text may hold anything
            failed.append(f"{_safe(name)}: the old entry could not be deleted.")
    return KeychainResult(
        KeychainOutcome.FAILED if failed else KeychainOutcome.MOVED, tuple(failed)
    )


def _renamed(name: str) -> str:
    return NEW_VARIABLE_PREFIX + name.removeprefix(OLD_VARIABLE_PREFIX)


def old_variable_warnings(environ: Mapping[str, str]) -> list[str]:
    """One line per set old variable, naming the new one. Values are never shown."""
    return [
        f"{name} is set but no longer used: use {_renamed(name)}."
        for name in sorted(environ)
        if name.startswith(OLD_VARIABLE_PREFIX) and name != OLD_VARIABLE_PREFIX
    ]


def _recorded_pid(old_home: Path) -> int | None:
    try:
        pid = json.loads((old_home / OLD_PID_NAME).read_bytes())["pid"]
    except OSError, ValueError, KeyError, TypeError:
        return None
    return pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None


def old_server_message(old_home: Path, is_alive: Callable[[int], bool]) -> str | None:
    """A sentence telling the user to stop the old server, if one is still running."""
    pid = _recorded_pid(old_home)
    if pid is None or not is_alive(pid):
        return None
    return (
        f"The old {OLD_COMMAND} server is still running (process {pid}):"
        f" stop it with `{OLD_STOP_COMMAND}`, then start this program again."
        f" If no old server is running, delete {_safe(old_home / OLD_PID_NAME)} and start again."
    )
