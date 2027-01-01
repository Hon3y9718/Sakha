"""Release dry run: builds and checks everything a release would publish, and publishes nothing.

Usage: release_dry_run.py [--keep DIR]. Runs the version check, stages the runner, builds the wheel
and source archive into a temporary folder, checks them, prints the Homebrew formula and packs the
npm launcher without uploading it. No secret, no network upload.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def steps(out: Path) -> list[list[str]]:
    """The commands to run, in order (none of them publishes)."""
    py = [sys.executable]
    return [
        [*py, "scripts/check_versions.py"],
        [*py, "scripts/stage_runner.py"],
        ["uv", "build", "--out-dir", str(out)],
        [*py, "scripts/check_dist.py", str(out)],
        [*py, "scripts/make_formula.py", "WHEEL"],
        ["npm", "pack", "--dry-run", "./npm"],
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--keep", type=Path, help="build into this folder instead of a temporary one"
    )
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as temp:
        out = args.keep or Path(temp)
        for command in steps(out):
            if "WHEEL" in command:
                command = [
                    str(next(out.glob("*.whl"))) if part == "WHEEL" else part for part in command
                ]
            print("+", " ".join(command), flush=True)
            if subprocess.run(command, cwd=ROOT).returncode != 0:
                print("dry run failed", file=sys.stderr)
                return 1
    print("dry run passed: nothing was published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
