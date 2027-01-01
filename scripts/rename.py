"""Rename the product from the old name to Sakha across a git repository (docs/PLAN.md, REN-1).

    uv run python scripts/rename.py [--dry-run] [--root PATH]

Moves tracked paths with `git mv` and rewrites tracked text files by exact, case-preserving
patterns. Lock files, binary files, LICENSE and the allow-list in `rename_allow.py` are not
rewritten. Running it twice changes nothing the second time.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

try:
    from scripts import rename_allow as allow
except ModuleNotFoundError:  # run as `python scripts/rename.py`
    import rename_allow as allow  # pyright: ignore[reportMissingImports]

PENDING_TEST = "scripts/pending/test_no_old_name.py"
FINAL_TEST = "tests/test_no_old_name.py"
_OLD_ANY_CASE = re.compile(allow.OLD, re.IGNORECASE)


@dataclass(frozen=True)
class Change:
    path: str
    line: int
    before: str
    after: str


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=True, text=True
    ).stdout


def tracked(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def rewrite_line(path: str, line: str) -> str:
    """The line after renaming, honouring the allow-list rules."""
    if allow.is_code_allowed(path):
        return allow.IMPORT_FORMS.sub(allow.NEW, line)
    if allow.is_allowed_file(path) or allow.is_historic_decision(path, line):
        return line
    return allow.new_path(line)


def plan_text(root: Path, paths: Sequence[str]) -> tuple[dict[str, str], list[Change]]:
    """New contents of every file that changes, and the changed lines."""
    contents: dict[str, str] = {}
    changes: list[Change] = []
    for rel in paths:
        if allow.is_lock_or_licence(rel):
            continue
        text = allow.read_text(root / rel)
        if text is None or not _OLD_ANY_CASE.search(text):
            continue
        lines = text.splitlines(keepends=True)
        new_lines = [rewrite_line(rel, line) for line in lines]
        for n, (a, b) in enumerate(zip(lines, new_lines, strict=True), 1):
            if a != b:
                changes.append(Change(rel, n, a.rstrip("\r\n"), b.rstrip("\r\n")))
        if new_lines != lines:
            contents[rel] = "".join(new_lines)
    return contents, changes


def plan_moves(paths: Sequence[str]) -> list[tuple[str, str]]:
    """The `git mv` steps, outermost folders first, until no path carries the old name."""
    current = list(paths)
    steps: list[tuple[str, str]] = []
    while True:
        round_moves: dict[str, str] = {}
        for p in current:
            parts = p.split("/")
            for i, part in enumerate(parts):
                if allow.new_path(part) != part:
                    old = "/".join(parts[: i + 1])
                    new = "/".join([*parts[:i], allow.new_path(part)])
                    round_moves.setdefault(old, new)
                    break
        if not round_moves:
            return steps
        steps.extend(round_moves.items())
        current = [_apply(p, round_moves) for p in current]


def _apply(path: str, moves: dict[str, str]) -> str:
    for old, new in moves.items():
        if path == old or path.startswith(old + "/"):
            return new + path[len(old) :]
    return path


def leftovers(root: Path, paths: Sequence[str]) -> list[str]:
    """Old-name mentions that remain in allow-listed files, as `path:line`."""
    found: list[str] = []
    for rel in paths:
        if allow.is_lock_or_licence(rel):
            continue
        text = allow.read_text(root / rel)
        if text is None:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if _OLD_ANY_CASE.search(line) and (
                allow.is_allowed_file(rel) or allow.is_historic_decision(rel, line)
            ):
                found.append(f"{rel}:{n}")
    return found


def run(root: Path, *, dry_run: bool) -> int:
    paths = tracked(root)
    contents, changes = plan_text(root, paths)
    moves = plan_moves(paths)
    for old, new in moves:
        print(f"move {old} -> {new}")
    for c in changes:
        print(f"{c.path}:{c.line}: {c.before}\n{' ' * len(c.path)}  -> {c.after}")
    clashes = [new for _, new in moves if (root / new).exists()]
    if clashes:
        print(f"refusing to run: these targets already exist: {', '.join(clashes)}")
        return 1
    if not dry_run:
        for rel, text in contents.items():
            (root / rel).write_bytes(text.encode("utf-8"))
        for old, new in moves:
            (root / new).parent.mkdir(parents=True, exist_ok=True)
            git(root, "mv", old, new)
        if (root / PENDING_TEST).exists():
            (root / FINAL_TEST).parent.mkdir(parents=True, exist_ok=True)
            git(root, "mv", PENDING_TEST, FINAL_TEST)
    verb = "would change" if dry_run else "changed"
    print(
        f"{verb} {len(contents)} files, {len(changes)} lines, {len(moves)} moves"
        f"{' (dry run, nothing written)' if dry_run else ''}"
    )
    left = leftovers(root, tracked(root) if not dry_run else paths)
    print(f"{len(left)} old-name mentions kept in allow-listed files:")
    for item in left:
        print(f"  {item}")
    print("Reminder: uv.lock is not rewritten; run `uv lock` after the rename.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print the changes, write nothing")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()
    return run(root, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
