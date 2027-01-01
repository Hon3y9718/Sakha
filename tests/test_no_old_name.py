"""REN-1: no tracked text file carries the old product name, except the allow-list.

Kept in scripts/pending/ until the rename has been applied; scripts/rename.py then moves it to
tests/ so it only runs from that point.
"""

import re
import subprocess
from pathlib import Path

from scripts.rename_allow import (
    OLD,
    is_allowed_file,
    is_historic_decision,
    is_lock_or_licence,
    read_text,
)

_OLD_ANY_CASE = re.compile(OLD, re.IGNORECASE)


def find_hits(root: Path) -> list[str]:
    """Return `path:line` for every old-name mention in tracked files outside the allow-list."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode("utf-8")
    hits: list[str] = []
    for rel in filter(None, out.split("\0")):
        if is_allowed_file(rel):
            continue
        if _OLD_ANY_CASE.search(rel):
            hits.append(f"{rel}:0 (file name)")
        if is_lock_or_licence(rel):
            continue
        text = read_text(root / rel)
        if text is None:
            continue
        hits.extend(
            f"{rel}:{n}"
            for n, line in enumerate(text.splitlines(), 1)
            if _OLD_ANY_CASE.search(line) and not is_historic_decision(rel, line)
        )
    return hits


def _repo_root() -> Path:
    here = Path(__file__).resolve().parent
    top = subprocess.run(
        ["git", "-C", str(here), "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()
    return Path(top)


def test_ren_1_no_tracked_file_has_the_old_name() -> None:
    hits = find_hits(_repo_root())
    assert not hits, "old name found:\n" + "\n".join(hits)
