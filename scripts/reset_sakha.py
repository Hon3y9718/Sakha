"""Wipes Sakha with `sakha uninstall --complete-removal`, then optionally installs it again.

Usage: uv run python scripts/reset_sakha.py [--yes] [--install script|pypi|brew|npm|checkout]
       [--version X]
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

CHANNELS = ("script", "pypi", "brew", "npm", "checkout")
ROOT = Path(__file__).resolve().parents[1]
RELEASES = "https://github.com/Sakha-AI/Sakha/releases"
_VERSION = re.compile(r"[0-9A-Za-z.+-]+")

# Runs a program with the terminal attached; returns its exit code (127 if it is missing).
Runner = Callable[[Sequence[str]], int]


class UsageError(Exception):
    """A wrong option; the message says which."""


def _run(command: Sequence[str]) -> int:
    try:
        return subprocess.run(list(command), check=False).returncode
    except OSError:
        return 127


def _options(argv: Sequence[str]) -> tuple[bool, str | None, str | None]:
    yes = False
    channel: str | None = None
    version: str | None = None
    words = list(argv)
    while words:
        word = words.pop(0)
        if word == "--yes" and not yes:
            yes = True
        elif word in ("--install", "--version") and words:
            value = words.pop(0)
            if word == "--install" and channel is None:
                channel = value
            elif word == "--version" and version is None:
                version = value
            else:
                raise UsageError(f"{word} was given twice")
        else:
            raise UsageError(f"cannot use {word!r} here (or it needs a value)")
    if channel is not None and channel not in CHANNELS:
        raise UsageError(f"unknown channel {channel!r}; use one of {', '.join(CHANNELS)}")
    if channel == "script" and version is None:
        raise UsageError("the script channel needs --version")
    if version is not None:
        if channel is None:
            raise UsageError("--version needs --install")
        if channel in ("brew", "checkout"):
            raise UsageError(f"--version cannot be used with {channel}")
        if not _VERSION.fullmatch(version):
            raise UsageError("a version is letters, digits and . + - only")
    return yes, channel, version


def _install_command(channel: str, version: str | None) -> list[str]:
    match channel:
        case "script":
            url = f"{RELEASES}/download/v{version}/install.sh"
            fetch = f'f=$(mktemp) && curl -fsSL {url} -o "$f" && sh "$f"'
            return ["sh", "-c", fetch]
        case "pypi":
            return ["uv", "tool", "install", f"sakha=={version}" if version else "sakha"]
        case "brew":
            return ["brew", "install", "Sakha-AI/sakha/sakha"]
        case "npm":
            return [
                "npm",
                "i",
                "-g",
                f"@sakha-ai/sakha@{version}" if version else "@sakha-ai/sakha",
            ]
        case _:
            return ["uv", "tool", "install", str(ROOT)]


def main(argv: Sequence[str] | None = None, run: Runner = _run) -> int:
    """Returns 0 when done, 2 for a wrong option, else the exit code of the step that failed."""
    try:
        yes, channel, version = _options(sys.argv[1:] if argv is None else argv)
    except UsageError as error:
        print(f"reset_sakha: {error}", file=sys.stderr)
        return 2
    steps = [["sakha", "uninstall", "--complete-removal", *(["--yes"] if yes else [])]]
    if channel is not None:
        steps += [_install_command(channel, version), ["sakha", "--version"]]
    for step in steps:
        code = run(step)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
