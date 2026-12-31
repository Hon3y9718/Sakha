"""Checks the mutation workflow's inputs and prints the job matrix as JSON.

Usage: mutation_targets.py REF TARGETS MAX_CHILDREN OS. Exit 0 when all are safe, 1 when not,
2 on bad usage. Nothing here reads a secret or the network.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence

_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}")
# Letters, digits, dot, underscore, star, and the mutant-name separator (U+01C1).
_TARGET = re.compile(r"[A-Za-z0-9_.*\u01c1]{1,200}")
_OSES = ("ubuntu-latest", "macos-latest")
_MAX_TARGETS = 50
_MAX_CHILDREN = 8


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def main(argv: Sequence[str]) -> int:
    if len(argv) != 4:
        print("usage: mutation_targets.py REF TARGETS MAX_CHILDREN OS", file=sys.stderr)
        return 2
    ref, raw_targets, max_children, os_name = argv
    if not _REF.fullmatch(ref) or ".." in ref:
        return _fail("the ref may hold only letters, digits and . _ / -")
    if not max_children.isascii() or not max_children.isdigit():
        return _fail("max_children must be a whole number")
    if not 1 <= int(max_children) <= _MAX_CHILDREN:
        return _fail(f"max_children must be from 1 to {_MAX_CHILDREN}")
    if os_name not in _OSES:
        return _fail(f"os must be one of {', '.join(_OSES)}")
    try:
        targets = json.loads(raw_targets)
    except ValueError:
        return _fail("targets must be a JSON list of strings")
    if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):  # pyright: ignore[reportUnknownVariableType]
        return _fail("targets must be a JSON list of strings")
    patterns: list[str] = list(dict.fromkeys(targets))  # pyright: ignore[reportUnknownArgumentType]
    if not patterns:
        return _fail("give at least one target: a whole-package run crashes, so name functions")
    if len(patterns) > _MAX_TARGETS:
        return _fail(f"at most {_MAX_TARGETS} targets per run")
    if not all(_TARGET.fullmatch(t) for t in patterns):
        return _fail("a target may hold only letters, digits, . _ * and the mutant separator")
    include = [{"id": str(i), "target": t} for i, t in enumerate(patterns, 1)]
    print(json.dumps({"include": include}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
