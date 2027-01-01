"""Folder grants and the rule for places that may never be granted. No I/O."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Literal

from agentos.core.time import Timestamp

type Mode = Literal["read", "write"]
MODES: tuple[Mode, ...] = ("read", "write")

# System places; a folder in or under one is never granted (macOS real forms included).
_SYSTEM = (
    ("system",),
    ("library",),
    ("etc",),
    ("private", "etc"),
    ("usr",),
    ("bin",),
    ("sbin",),
)
_VAR = (("var",), ("private", "var"))
_VAR_TEMP = "folders"  # per-user temporary folders live here; they are not system state
_CREDENTIAL_NAMES = (".ssh", ".gnupg", ".aws", "keychains")
_KEYCHAIN_SUFFIXES = (".keychain", ".keychain-db")


@dataclass(frozen=True, slots=True)
class Grant:
    """A folder the user allowed: its resolved absolute path, how far, when and where."""

    path: str
    mode: Mode
    given_at: Timestamp
    channel: str


def fold(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Names as a case-insensitive volume reads them (macOS ignores case by default)."""
    return tuple(unicodedata.normalize("NFC", part).casefold() for part in parts)


def refusal(
    parts: tuple[str, ...],
    *,
    home: tuple[str, ...],
    agentos_home: tuple[str, ...],
    from_config: bool = False,
) -> str | None:
    """Why a folder (given as resolved path parts) may never be granted, or None if it may.

    `from_config` is for folders the user wrote in the config file: the home folder itself, and
    a folder that contains AgentOS's own folder (kept out by the file tools), are let through.
    """
    path, home, agentos = fold(parts), fold(home), fold(agentos_home)
    if not path:
        return "the root folder cannot be granted"
    if path == home and not from_config:
        return "the home folder itself cannot be granted; grant a folder inside it"
    if _inside(path, agentos):
        return "AgentOS's own folder cannot be granted"
    if _inside(path, (*home, "library")):
        return "the Library folder cannot be granted"
    if any(_inside(path, system) for system in _SYSTEM):
        return "system folders cannot be granted"
    if any(_inside(path, var) and path[len(var) : len(var) + 1] != (_VAR_TEMP,) for var in _VAR):
        return "system folders cannot be granted"
    if _holds_credentials(path):
        return "folders that hold keys or credentials cannot be granted"
    protected = (*(() if from_config and path == home else (home,)), *_SYSTEM, *_VAR)
    protected += () if from_config else (agentos,)
    if any(path == place[: len(path)] for place in protected):
        return "a folder that holds a protected place cannot be granted"
    return None


def _inside(path: tuple[str, ...], folder: tuple[str, ...]) -> bool:
    return path[: len(folder)] == folder


def _holds_credentials(path: tuple[str, ...]) -> bool:
    return any(
        name in _CREDENTIAL_NAMES
        or name.endswith(_KEYCHAIN_SUFFIXES)
        or (name == ".config" and path[i + 1 : i + 2] in ((), ("gcloud",)))
        for i, name in enumerate(path)
    )
