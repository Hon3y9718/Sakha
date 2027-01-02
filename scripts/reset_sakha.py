"""Resets this computer to a first-time state for Sakha, so it can be tested again by hand.

Dry run by default: it lists what it would remove and deletes nothing. `--yes` (or typing the word
`reset`) removes the server, the Sakha folders (home, connector state, workspace, and the old
names), the keychain entries and every installed copy. `--install CHANNEL` then installs again.
`--home PATH` redirects the folder reset to PATH (a test home) and leaves the keychain, the server
and the installed copies alone.

Usage: uv run python scripts/reset_sakha.py [--yes] [--install script|pypi|brew|npm|checkout]
       [--version X] [--home PATH]
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sakha.cli.daemon import ServerInfo

CHANNELS = ("script", "pypi", "brew", "npm", "checkout")


class ResetError(Exception):
    """The reset cannot go on. The message says why."""


class Keychain(Protocol):
    """The part of the system keychain the reset uses."""

    def get_password(self, service: str, username: str, /) -> str | None: ...

    def delete_password(self, service: str, username: str, /) -> None: ...


# Runs a program; returns its exit code and output (127 and "" when the program is missing).
Runner = Callable[[Sequence[str]], tuple[int, str]]


@dataclass(frozen=True, slots=True)
class Machine:
    """Everything outside the script that it touches, so tests can stand in for it."""

    user_home: Path
    environ: Mapping[str, str]
    keychain: Keychain
    run: Runner
    running: Callable[[Path], ServerInfo | None]
    stop: Callable[[Path], ServerInfo | None]
    interactive: bool
    ask: Callable[[str], str]
    out: Callable[[str], None]
    err: Callable[[str], None]


def run_reset(machine: Machine, argv: Sequence[str]) -> int:
    """Runs one reset; returns the exit code (0 done or listed, 1 failed, 2 refused)."""
    raise NotImplementedError


def main(argv: Sequence[str] | None = None) -> int:
    """The command line entry: the real computer."""
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
