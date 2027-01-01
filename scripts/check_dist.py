"""Release archive check (docs/PLAN.md, REL 2, 3), run on the built wheel and sdist.

Fails when the tag is not `v` plus the version in `pyproject.toml`, when an archive holds a file
outside the package, a file named like a secret, or text shaped like a key. Findings name the file,
never the matching text.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Iterator, Sequence
from pathlib import Path

_GUARD = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "guard.py"
_RELEASE = re.compile(r"\d+(\.\d+){2,3}")
# The only files the packaged shell runner may hold besides its installed dependencies.
_RUNNER = {
    "runner.mjs",
    "denials.mjs",
    "network.mjs",
    "protocol.mjs",
    "package.json",
    "package-lock.json",
}


def _guard_patterns() -> tuple[re.Pattern[str], re.Pattern[str]]:
    """The guard hook's key text and key file patterns, so there is one list of key shapes."""
    spec = importlib.util.spec_from_file_location("guard", _GUARD)
    assert spec is not None
    assert spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard.KEY_TEXT, guard.KEY_FILE


KEY_TEXT, KEY_FILE = _guard_patterns()


def _members(path: Path) -> Iterator[tuple[str, bytes]]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    yield info.filename, archive.read(info)
        return
    with tarfile.open(path, "r:gz") as archive:
        for info in archive.getmembers():
            file = archive.extractfile(info) if info.isfile() else None
            if file is not None:
                yield info.name, file.read()
            elif not info.isdir():
                yield info.name, b""


def _runner_file_ok(name: str) -> bool:
    """A file under `sakha/` is fine unless it sits in the runner folder and is not allowed."""
    _, found, inner = name.partition("sakha/srt-runner/")
    return not found or inner in _RUNNER or inner.startswith("node_modules/")


def _allowed(name: str, version: str, wheel: bool) -> bool:
    if wheel:
        return name.startswith(f"sakha-{version}.dist-info/") or (
            name.startswith("sakha/") and _runner_file_ok(name)
        )
    root = f"sakha-{version}/"
    inner = name.removeprefix(root)
    top = {"PKG-INFO", "pyproject.toml", "pyproject.toml.orig", "LICENSE", "Readme.md"}
    return name.startswith(root) and (
        inner in top or (inner.startswith("src/sakha/") and _runner_file_ok(inner))
    )


def archive_problems(path: Path, version: str) -> list[str]:
    """Every finding in one archive, each naming the file."""
    problems: list[str] = []
    for name, data in _members(path):
        shown = f"{path.name}: {name!r}"
        if not _allowed(name, version, path.suffix == ".whl"):
            problems.append(f"{shown} is not part of the package")
        if KEY_FILE.search(name):
            problems.append(f"{shown} is named like a secret")
        if KEY_TEXT.search(data.decode("latin-1")):
            problems.append(f"{shown} holds text shaped like a key")
    return problems


def check(dist: Path, version: str, tag: str | None) -> list[str]:
    """All findings for the archives in `dist`, and the tag when one is given."""
    problems: list[str] = []
    if not _RELEASE.fullmatch(version):
        problems.append(f"version {version!r} is not 3 or 4 numbers")
    if tag is not None and tag != f"v{version}":
        problems.append(f"tag {tag!r} is not 'v{version}'")
    for pattern in ("*.whl", "*.tar.gz"):
        found = sorted(dist.glob(pattern))
        if len(found) != 1:
            problems.append(f"expected one {pattern} in {dist}, found {len(found)}")
        for path in found:
            problems.extend(archive_problems(path, version))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Exit 0 when the archives are fit to publish, 1 with the findings on stderr otherwise."""
    parser = argparse.ArgumentParser(description="Check the built package before a release.")
    parser.add_argument("dist", type=Path)
    parser.add_argument("--tag", help="the pushed tag, checked against the version")
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    args = parser.parse_args(argv)
    version = str(tomllib.loads(args.pyproject.read_text())["project"]["version"])
    problems = check(args.dist, version, args.tag)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"sakha {version}: archives checked")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
