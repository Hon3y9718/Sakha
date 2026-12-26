"""Checks the two inputs of the mutation workflow before they reach a shell (docs/PLAN.md, CIM 2).

Usage: check_mutation_input.py REF PATTERN. Exit 0 when both are safe, 1 when not, 2 on bad usage.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Sequence

_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}")
# Letters, digits, dot, underscore, star, and the mutant-name separator (U+01C1).
_PATTERN = re.compile(r"[A-Za-z0-9_.*\u01c1]{1,200}")


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        print("usage: check_mutation_input.py REF PATTERN", file=sys.stderr)
        return 2
    ref, pattern = argv
    if not _REF.fullmatch(ref) or ".." in ref:
        print("the branch name may hold only letters, digits and . _ / -", file=sys.stderr)
        return 1
    if not _PATTERN.fullmatch(pattern):
        print(
            "the pattern may hold only letters, digits, . _ * and the mutant separator",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
