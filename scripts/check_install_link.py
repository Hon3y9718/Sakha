"""Checks that two install links serve the same bytes (docs/PLAN.md, INS-10).

Usage: check_install_link.py URL_A URL_B. Each is an https URL or a local file (for tests). Exit 0
when both have the same SHA-256, 1 when they differ, when a URL is not https, when a redirect
leaves https, or when one cannot be read.

The owner's redirect rule (set up by the owner on the domain, never by an agent): the short
install address is only a redirect to the install.sh asset of the release on GitHub, and the
.sha256 address to the checksum of that asset. Before 1.0 every version is a pre-release, so
`releases/latest` does not work and the rule names the exact tag; the release checklist updates
the rule for each release. Run this script on the short link and the release asset after each
change. The domain itself is not written down here.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import override
from urllib.request import Request

TIMEOUT_SECONDS = 30


class LinkError(Exception):
    """A link cannot be read safely."""


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses a redirect to anything but https."""

    @override
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> Request | None:
        if not newurl.startswith("https://"):
            raise LinkError(f"{req.full_url} redirects to {newurl}, which is not https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)  # pyright: ignore[reportArgumentType]


def fingerprint(source: str) -> str:
    """The SHA-256 of what a link or file serves."""
    if source.startswith("http://"):
        raise LinkError(f"{source} is not https")
    if not source.startswith("https://"):
        try:
            return hashlib.sha256(Path(source).read_bytes()).hexdigest()
        except OSError as error:
            raise LinkError(f"cannot read {source}: {error}") from error
    opener = urllib.request.build_opener(HttpsOnlyRedirect)
    try:
        with opener.open(source, timeout=TIMEOUT_SECONDS) as response:
            return hashlib.sha256(response.read()).hexdigest()
    except (urllib.error.URLError, OSError) as error:
        raise LinkError(f"cannot read {source}: {error}") from error


def main(argv: Sequence[str] | None = None) -> int:
    """Exit 0 when both links serve the same file, 1 otherwise."""
    parser = argparse.ArgumentParser(description="Compare what two install links serve.")
    parser.add_argument("first")
    parser.add_argument("second")
    args = parser.parse_args(argv)
    try:
        first, second = fingerprint(args.first), fingerprint(args.second)
    except LinkError as error:
        print(error, file=sys.stderr)
        return 1
    if first != second:
        print(f"the links differ: {first} and {second}", file=sys.stderr)
        return 1
    print(f"both links serve {first}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
