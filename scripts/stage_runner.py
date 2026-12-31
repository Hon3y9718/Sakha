"""Copies `srt-runner/` into the package so the built wheel carries the shell runner.

Run before `uv build` (PLAN INS-1): the runner sources and lock file are copied without their
tests, and the production dependencies are installed from the lock file with no install scripts.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path


def stage(root: Path, install: bool = True) -> Path:
    """Puts a clean runner folder at `src/agentos/srt-runner` and returns it."""
    target = root / "src" / "agentos" / "srt-runner"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(
        root / "srt-runner", target, ignore=shutil.ignore_patterns("tests", "node_modules")
    )
    if install:
        subprocess.run(["npm", "ci", "--omit=dev", "--ignore-scripts"], cwd=target, check=True)
    return target


def main(argv: Sequence[str] | None = None) -> int:
    """Stages the runner of the project in the current folder (or the one given)."""
    parser = argparse.ArgumentParser(description="Put the shell runner into the package.")
    parser.add_argument("root", type=Path, nargs="?", default=Path())
    stage(parser.parse_args(argv).root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
