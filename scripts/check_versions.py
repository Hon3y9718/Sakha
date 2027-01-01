"""Release version check (docs/PLAN.md, INS-7): every channel carries one version.

Usage: check_versions.py [--tag vX.Y.Z]. Exit 0 when `pyproject.toml`, `npm/package.json` and the
default version in `install.sh` agree (and with the tag minus its leading `v`, when given), else 1.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

_DEFAULT = re.compile(r'^\s*default_version="([^"]+)"', re.M)


def versions(root: Path) -> dict[str, str]:
    """The version each channel file carries."""
    pyproject = tomllib.loads((root / "pyproject.toml").read_text())
    found = _DEFAULT.search((root / "install.sh").read_text())
    return {
        "pyproject.toml": pyproject["project"]["version"],
        "npm/package.json": json.loads((root / "npm/package.json").read_text())["version"],
        "install.sh": found.group(1) if found else "(missing)",
    }


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="the release tag, for example v0.0.1")
    args = parser.parse_args(argv)
    found = versions(root or Path(__file__).resolve().parents[1])
    if args.tag is not None:
        found["tag"] = args.tag.removeprefix("v")
    if len(set(found.values())) != 1:
        for name, version in found.items():
            print(f"{name}: {version}", file=sys.stderr)
        print("The versions differ.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
