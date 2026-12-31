"""License check for rule 13: every locked dependency must have an allowed license.

Reads `uv.lock` (all groups, installed or not), `srt-runner/package-lock.json` and
`docs-site/package-lock.json`.
Unknown or ambiguous licenses fail. Overrides live in `tests/license_overrides.toml`.
It also checks the files copied into the web interface's `static/vendor/` against the list in
`src/agentos/web/vendored.toml`: allowed license, same hash, and nothing unlisted.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import re
import sys
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from email.parser import Parser
from pathlib import Path
from typing import Literal, cast

# CLAUDE.md rule 13. MPL-2.0 is for unmodified third-party packages only.
ALLOWED: frozenset[str] = frozenset(
    {
        "MIT",
        "MIT-0",
        "Apache-2.0",
        "Apache-2.0 WITH LLVM-exception",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "Zlib",
        "Unicode-3.0",
        "PSF-2.0",
        "Unlicense",
        "CC0-1.0",
        "MPL-2.0",
        "BlueOak-1.0.0",
        "0BSD",
    }
)

# OFL-1.1 is allowed for font files only (DECISIONS 2026-12-24).
FONT_LICENSES: frozenset[str] = frozenset({"OFL-1.1"})
FONT_SUFFIX = ".woff2"
VENDORED_LIST = Path("src/agentos/web/vendored.toml")
VENDOR_DIR = Path("src/agentos/web/static/vendor")

# Folders whose package-lock.json is checked.
NPM_PROJECTS = ("srt-runner", "docs-site")

Ecosystem = Literal["python", "npm"]

# Classifiers that name exactly one license. "BSD License" is left out on purpose: it could be
# BSD-2 or BSD-3 (or 4), so it needs a reviewed override.
_CLASSIFIERS: dict[str, str] = {
    "License :: OSI Approved :: MIT License": "MIT",
    "License :: OSI Approved :: Apache Software License": "Apache-2.0",
    "License :: OSI Approved :: ISC License (ISCL)": "ISC",
    "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0",
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "License :: OSI Approved :: zlib/libpng License": "Zlib",
    "License :: OSI Approved :: The Unlicense (Unlicense)": "Unlicense",
    "License :: CC0 1.0 Universal (CC0 1.0) Public Domain Dedication": "CC0-1.0",
}

_TOKEN = re.compile(r"\s*(\(|\)|[A-Za-z0-9][A-Za-z0-9.+\-]*)")
_EXACT_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+!_\-]*")
_OVERRIDE_KEYS = {"ecosystem", "name", "version", "license", "reason"}


class LicenseError(ValueError):
    """An unreadable license expression, override file or lock file."""


@dataclass(frozen=True, slots=True)
class Package:
    """A locked dependency. `license` is an SPDX expression, or None if unreadable."""

    ecosystem: Ecosystem
    name: str
    version: str
    license: str | None


@dataclass(frozen=True, slots=True)
class Override:
    """A reviewed license for one exact package version."""

    ecosystem: Ecosystem
    name: str
    version: str
    license: str
    reason: str


MetadataLookup = Callable[[str, str], str | None]


def evaluate_expression(expression: str, allowed: frozenset[str] = ALLOWED) -> bool:
    """True if the SPDX expression is satisfied by `allowed`; raises `LicenseError` if malformed."""
    tokens = _tokenize(expression)
    parser = _ExpressionParser(tokens, frozenset(a.lower() for a in allowed))
    result = parser.expression()
    if parser.position != len(tokens):
        raise LicenseError(f"unexpected {tokens[parser.position]!r} in license {expression!r}")
    return result


def _tokenize(expression: str) -> list[str]:
    text = expression.strip()
    tokens: list[str] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise LicenseError(f"cannot read license expression {expression!r}")
        tokens.append(match.group(1))
        position = match.end()
    if not tokens:
        raise LicenseError("empty license expression")
    return tokens


class _ExpressionParser:
    """expression := term (OR term)*; term := factor (AND factor)*; AND binds tighter than OR."""

    def __init__(self, tokens: list[str], allowed_lower: frozenset[str]) -> None:
        self._tokens = tokens
        self._allowed = allowed_lower
        self.position = 0

    def _peek(self) -> str | None:
        return self._tokens[self.position] if self.position < len(self._tokens) else None

    def _next(self) -> str:
        token = self._peek()
        if token is None:
            raise LicenseError("license expression ends too early")
        self.position += 1
        return token

    def expression(self) -> bool:
        result = self._term()
        while self._peek() == "OR":
            self._next()
            right = self._term()  # parsed even when the left side already decides it
            result = result or right
        return result

    def _term(self) -> bool:
        result = self._factor()
        while self._peek() == "AND":
            self._next()
            right = self._factor()
            result = result and right
        return result

    def _factor(self) -> bool:
        token = self._next()
        if token == "(":
            result = self.expression()
            if self._next() != ")":
                raise LicenseError("expected ')' in license expression")
            return result
        name = self._identifier(token)
        if self._peek() == "WITH":
            self._next()
            name = f"{name} WITH {self._identifier(self._next())}"
        return name.lower() in self._allowed

    @staticmethod
    def _identifier(token: str) -> str:
        if token in {"(", ")", "AND", "OR", "WITH"}:
            raise LicenseError(f"expected a license id, found {token!r}")
        return token


def license_from_metadata(metadata_text: str) -> str | None:
    """The license of a Python package from its METADATA text, or None if not readable.

    Reads License-Expression, then License classifiers. The free-text License field is never
    used. A classifier that names no single license makes the whole result None.
    """
    message = Parser().parsestr(metadata_text)
    expression = " ".join((message.get("License-Expression") or "").split())
    if expression:
        return expression
    classifiers = [
        c.strip() for c in message.get_all("Classifier", []) if c.strip().startswith("License ::")
    ]
    licenses: set[str] = set()
    for classifier in classifiers:
        mapped = _CLASSIFIERS.get(classifier)
        if mapped is None:
            return None
        licenses.add(mapped)
    return " AND ".join(sorted(licenses)) if licenses else None


def installed_metadata(name: str, version: str) -> str | None:
    """METADATA text of the installed package, or None if missing or a different version."""
    try:
        distribution = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    if distribution.version != version:
        return None
    return distribution.read_text("METADATA")


def read_uv_lock(text: str) -> list[tuple[str, str]]:
    """(name, version) of every locked package except the project itself."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise LicenseError(f"uv.lock is not valid TOML: {error}") from error
    found: list[tuple[str, str]] = []
    for entry in cast("list[dict[str, object]]", data.get("package", [])):
        source = entry.get("source")
        if isinstance(source, dict):
            fields = cast("dict[str, object]", source)
            if "." in (fields.get("editable"), fields.get("virtual")):
                continue
        name, version = entry.get("name"), entry.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise LicenseError(f"uv.lock package without a name and version: {entry!r}")
        found.append((name, version))
    return found


def read_npm_lock(text: str) -> list[Package]:
    """Every package in a package-lock.json except the root."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise LicenseError(f"package-lock.json is not valid JSON: {error}") from error
    entries = cast("dict[str, object]", data).get("packages") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise LicenseError("package-lock.json needs lockfileVersion 2 or 3 (a 'packages' table)")
    found: list[Package] = []
    for path, entry in cast("dict[str, dict[str, object]]", entries).items():
        if path == "" or entry.get("link") is True:
            continue
        version = entry.get("version")
        if not isinstance(version, str):
            raise LicenseError(f"package-lock.json entry {path!r} has no version")
        declared = entry.get("license")
        found.append(
            Package(
                "npm",
                path.rsplit("node_modules/", 1)[-1],
                version,
                declared if isinstance(declared, str) and declared.strip() else None,
            )
        )
    return found


def collect_python(lock_text: str, metadata_for: MetadataLookup) -> list[Package]:
    """Locked Python packages with their licenses."""
    packages: list[Package] = []
    for name, version in read_uv_lock(lock_text):
        text = metadata_for(name, version)
        packages.append(
            Package("python", name, version, license_from_metadata(text) if text else None)
        )
    return packages


def load_overrides(text: str) -> list[Override]:
    """Parses `license_overrides.toml`; raises `LicenseError` for incomplete entries."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise LicenseError(f"license overrides are not valid TOML: {error}") from error
    if set(data) - {"override"}:
        raise LicenseError(f"unknown keys in license overrides: {sorted(set(data) - {'override'})}")
    overrides: list[Override] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in cast("list[dict[str, object]]", data.get("override", [])):
        if set(entry) - _OVERRIDE_KEYS:
            raise LicenseError(f"unknown keys in override {entry!r}")
        ecosystem = entry.get("ecosystem", "python")
        if ecosystem not in ("python", "npm"):
            raise LicenseError(f"override ecosystem must be 'python' or 'npm': {entry!r}")
        fields: dict[str, str] = {}
        for key in ("name", "version", "license", "reason"):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                raise LicenseError(f"override needs a non-empty {key}: {entry!r}")
            fields[key] = value.strip()
        if not _EXACT_VERSION.fullmatch(fields["version"]):
            raise LicenseError(f"override version must be exact, not a range: {entry!r}")
        override = Override(
            ecosystem, fields["name"], fields["version"], fields["license"], fields["reason"]
        )
        key = _key(override.ecosystem, override.name, override.version)
        if key in seen:
            raise LicenseError(f"two overrides for {override.name} {override.version}")
        seen.add(key)
        overrides.append(override)
    return overrides


def _key(ecosystem: str, name: str, version: str) -> tuple[str, str, str]:
    if ecosystem == "python":
        name = re.sub(r"[-_.]+", "-", name).lower()
    return (ecosystem, name, version)


def check(
    packages: Sequence[Package],
    overrides: Sequence[Override],
    allowed: frozenset[str] = ALLOWED,
) -> list[str]:
    """Findings for packages with missing or disallowed licenses and for stale overrides."""
    by_key = {_key(o.ecosystem, o.name, o.version): o for o in overrides}
    used: set[tuple[str, str, str]] = set()
    findings: list[str] = []
    for package in packages:
        key = _key(package.ecosystem, package.name, package.version)
        override = by_key.get(key)
        if override is not None:
            used.add(key)
        spdx = override.license if override else package.license
        label = f"{package.ecosystem} package {package.name} {package.version}"
        if spdx is None:
            reason = "need License-Expression or an unambiguous classifier"
            findings.append(f"{label}: no readable license ({reason})")
            continue
        suffix = " (from override)" if override else ""
        try:
            is_allowed = evaluate_expression(spdx, allowed)
        except LicenseError as error:
            findings.append(f"{label}: license {spdx!r}{suffix} cannot be read: {error}")
            continue
        if not is_allowed:
            findings.append(f"{label}: license {spdx}{suffix} is not on the allowlist")
    findings.extend(
        f"stale override for {o.name} {o.version}: that version is not in the lock file"
        for key, o in by_key.items()
        if key not in used
    )
    return findings


@dataclass(frozen=True, slots=True)
class VendoredFile:
    """One file copied into `static/vendor/`, with the hash it had when it was reviewed."""

    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class Vendored:
    """A package whose built files are copied into the project."""

    name: str
    version: str
    license: str
    license_file: str
    files: tuple[VendoredFile, ...]


def load_vendored(text: str) -> list[Vendored]:
    """Parses `vendored.toml`; raises `LicenseError` for incomplete entries."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise LicenseError(f"vendored list is not valid TOML: {error}") from error
    if set(data) - {"package"}:
        raise LicenseError(f"unknown keys in vendored list: {sorted(set(data) - {'package'})}")
    found: list[Vendored] = []
    for entry in cast("list[dict[str, object]]", data.get("package", [])):
        if set(entry) - {"name", "version", "license", "license_file", "file"}:
            raise LicenseError(f"unknown keys in vendored package {entry!r}")
        fields = {k: _text(entry, k) for k in ("name", "version", "license", "license_file")}
        files = tuple(
            VendoredFile(_text(item, "path"), _text(item, "sha256"))
            for item in cast("list[dict[str, object]]", entry.get("file", []))
        )
        if not files:
            raise LicenseError(f"vendored package {fields['name']} lists no files")
        found.append(Vendored(files=files, **fields))
    return found


def _text(entry: dict[str, object], key: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LicenseError(f"vendored list needs a non-empty {key}: {entry!r}")
    return value.strip()


def check_vendored(root: Path) -> list[str]:
    """Findings for vendored files: license not allowed, hash changed, missing or unlisted."""
    list_file = root / VENDORED_LIST
    vendored = load_vendored(list_file.read_text(encoding="utf-8")) if list_file.is_file() else []
    vendor_dir = root / VENDOR_DIR
    findings: list[str] = []
    for package in vendored:
        label = f"vendored {package.name} {package.version}"
        paths = [f.path for f in package.files]
        if package.license_file not in paths:
            findings.append(f"{label}: license file {package.license_file} is not in its files")
        fonts_only = all(p.endswith(FONT_SUFFIX) for p in paths if p != package.license_file)
        allowed = ALLOWED | FONT_LICENSES if fonts_only else ALLOWED
        if not evaluate_expression(package.license, allowed):
            findings.append(
                f"{label}: license {package.license} is not on the allowlist for {', '.join(paths)}"
            )
        for item in package.files:
            file = vendor_dir / item.path
            if not file.is_file():
                findings.append(f"{label}: file {item.path} is missing")
            elif hashlib.sha256(file.read_bytes()).hexdigest() != item.sha256:
                findings.append(f"{label}: file {item.path} changed since it was reviewed")
    listed = {f.path for package in vendored for f in package.files}
    if vendor_dir.is_dir():
        findings.extend(
            f"vendored file {name} is not listed in {VENDORED_LIST}"
            for name in sorted(p.relative_to(vendor_dir).as_posix() for p in vendor_dir.rglob("*"))
            if (vendor_dir / name).is_file() and name not in listed
        )
    return findings


def run(root: Path, metadata_for: MetadataLookup) -> list[str]:
    """Checks the project at `root`."""
    lock = root / "uv.lock"
    if not lock.is_file():
        raise LicenseError(f"{lock} not found")
    packages = collect_python(lock.read_text(encoding="utf-8"), metadata_for)
    for folder in NPM_PROJECTS:
        npm_lock = root / folder / "package-lock.json"
        if npm_lock.is_file():
            packages.extend(read_npm_lock(npm_lock.read_text(encoding="utf-8")))
    overrides_file = root / "tests" / "license_overrides.toml"
    overrides = (
        load_overrides(overrides_file.read_text(encoding="utf-8"))
        if overrides_file.is_file()
        else []
    )
    return [*check(packages, overrides), *check_vendored(root)]


def main(argv: Sequence[str] | None = None, metadata_for: MetadataLookup | None = None) -> int:
    """Command line entry: exit code 0 if every license is allowed, 1 otherwise."""
    parser = argparse.ArgumentParser(description="Check dependency licenses against rule 13.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    try:
        findings = run(args.root, metadata_for or installed_metadata)
    except LicenseError as error:
        print(f"license check failed: {error}", file=sys.stderr)
        return 1
    for finding in findings:
        print(f"license check: {finding}", file=sys.stderr)
    if findings:
        return 1
    print("licenses ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
