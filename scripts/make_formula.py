"""Prints the Homebrew formula for a release (docs/PLAN.md, INS-4).

Usage: make_formula.py WHEEL [URL_PREFIX]. The version comes from the wheel's file name and the
SHA-256 from its bytes. A version or prefix with a shell or Ruby metacharacter is refused with
exit 2. Nothing here reads a secret or the network.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Sequence
from pathlib import Path

FORMULA_NAME = "sakha"
REPOSITORY = "https://github.com/Sakha-AI/Sakha"
_VERSION = re.compile(r"\d+(\.\d+)*((a|b|rc)\d+|\.dev\d+)?")
_PREFIX = re.compile(r"https://[A-Za-z0-9._~/-]+/")

_TEMPLATE = """\
class {cls} < Formula
  desc "Agent-first runtime that does tasks on your behalf"
  homepage "{repository}"
  url "{url}"
  version "{version}"
  sha256 "{sha256}"
  license "Apache-2.0"

  depends_on "node"
  depends_on "python@3.14"
  depends_on "uv"

  def install
    uv = Formula["uv"].opt_bin/"uv"
    system uv, "venv", "--python", Formula["python@3.14"].opt_bin/"python3.14", libexec
    cp cached_download, buildpath/"{wheel}"
    system uv, "pip", "install", "--python", libexec/"bin/python", buildpath/"{wheel}"
    bin.install_symlink libexec/"bin/{name}"
  end

  test do
    assert_match version.to_s, shell_output("#{{bin}}/{name} --version")
  end
end
"""


class FormulaError(Exception):
    """The wheel or an argument is not safe to put in a formula."""


def formula(wheel: Path, prefix: str | None) -> str:
    """The formula text for `wheel`; raises `FormulaError` on an unsafe name or prefix."""
    parts = wheel.name.split("-")
    if wheel.suffix != ".whl" or len(parts) < 5:
        raise FormulaError(f"{wheel.name} is not a wheel file name")
    version = parts[1]
    if not _VERSION.fullmatch(version):
        raise FormulaError("the version has characters a formula cannot hold safely")
    prefix = prefix or f"{REPOSITORY}/releases/download/v{version}/"
    if not _PREFIX.fullmatch(prefix):
        raise FormulaError("the URL prefix must be an https address ending in a slash")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", wheel.name):
        raise FormulaError("the wheel name has characters a formula cannot hold safely")
    return _TEMPLATE.format(
        cls=FORMULA_NAME.title().replace("-", ""),
        name=FORMULA_NAME,
        repository=REPOSITORY,
        wheel=wheel.name,
        url=prefix + wheel.name,
        version=version,
        sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="make_formula.py", description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("url_prefix", nargs="?")
    args = parser.parse_args(argv)
    try:
        sys.stdout.write(formula(args.wheel, args.url_prefix))
    except (FormulaError, OSError) as error:
        sys.stderr.write(f"make_formula: {error}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
