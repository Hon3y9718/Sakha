"""Checks that the provider API keys in `.env` are accepted. Never prints a key.

Calls each provider's free "list models" endpoint (no tokens, no cost). HTTP 200 means the key
is valid; it does not prove the account has credit for completions.

Usage: uv run python scripts/check_keys.py [--dry-run] [path/to/.env]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, cast


@dataclass(frozen=True, slots=True)
class Target:
    """A provider and how to reach its list-models endpoint."""

    label: str
    names: tuple[str, ...]
    url: str
    auth: Literal["bearer", "x-goog-api-key", "anthropic"]


TARGETS = (
    Target(
        "Together",
        ("TOGETHER_API_KEY", "TOGETHERAI_API_KEY"),
        "https://api.together.xyz/v1/models",
        "bearer",
    ),
    Target(
        "Gemini",
        ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
        "x-goog-api-key",
    ),
    Target("OpenAI", ("OPENAI_API_KEY",), "https://api.openai.com/v1/models", "bearer"),
    Target(
        "Anthropic",
        ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
        "https://api.anthropic.com/v1/models",
        "anthropic",
    ),
    Target("Groq", ("GROQ_API_KEY",), "https://api.groq.com/openai/v1/models", "bearer"),
)


@dataclass(frozen=True, slots=True)
class EnvKey:
    """A key-like value from `.env` and what was wrong with how it was written."""

    value: str
    problems: tuple[str, ...]


class HasStatus(Protocol):
    """The part of an HTTP response the check reads."""

    status: int


Opener = Callable[[urllib.request.Request], AbstractContextManager[HasStatus]]


def parse_env(text: str) -> dict[str, EnvKey]:
    """Key-like variables (names containing KEY or TOKEN) from the text of a `.env` file."""
    found: dict[str, EnvKey] = {}
    for raw in text.splitlines():
        line = raw.lstrip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.removeprefix("export ").split("=", 1)
        name = name.strip()
        if not any(word in name.upper() for word in ("KEY", "TOKEN")):
            continue
        outer = value.strip()
        spaces = outer != value
        quoted = len(outer) >= 2 and outer[0] == outer[-1] and outer[0] in "\"'"
        inner = outer[1:-1] if quoted else outer
        spaces = spaces or inner != inner.strip()
        value = inner.strip()
        problems = [
            *(["wrapped in quotes"] if quoted else []),
            *(["has leading/trailing spaces"] if spaces else []),
            *(["contains whitespace"] if any(c.isspace() for c in value) else []),
            *(["is empty"] if not value else []),
        ]
        found[name] = EnvKey(value, tuple(problems))
    return found


def request_for(target: Target, key: str) -> urllib.request.Request:
    """The GET request that lists models, with the key in a header only."""
    if target.auth == "x-goog-api-key":
        headers = {"x-goog-api-key": key}
    elif target.auth == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        headers = {"Authorization": f"Bearer {key}"}
    headers["User-Agent"] = "agentos-key-check"
    return urllib.request.Request(target.url, headers=headers, method="GET")


def check(target: Target, key: str, opener: Opener) -> str:
    """One status line for the provider. `run` removes the key if an error body echoed it."""
    try:
        with opener(request_for(target, key)) as response:
            return f"OK (HTTP {response.status})"  # urlopen raises HTTPError for 4xx and 5xx
    except urllib.error.HTTPError as error:
        return f"HTTP {error.code}: {_MEANINGS.get(error.code, 'unexpected')}{_identifiers(error)}"
    except OSError as error:  # URLError, timeouts and resets
        return f"could not connect ({type(error).__name__})"


_MEANINGS = {401: "key rejected", 403: "key not allowed here", 429: "rate limit or no quota"}
_IDENTIFIER = re.compile(r"[A-Za-z_.]{1,40}")


def _identifiers(error: urllib.error.HTTPError) -> str:
    """Short error identifiers from the body (never the message), as ` [code] [type]`."""
    try:
        body: object = json.loads(error.read().decode("utf-8", "replace"))
    except ValueError, OSError:
        return ""
    detail = cast("dict[str, object]", body).get("error") if isinstance(body, dict) else None
    if not isinstance(detail, dict):
        return ""
    fields = cast("dict[str, object]", detail)
    values = [fields.get(name) for name in ("code", "type", "status")]
    return "".join(f" [{v}]" for v in values if isinstance(v, str) and _IDENTIFIER.fullmatch(v))


def run(env: dict[str, EnvKey], opener: Opener, *, dry_run: bool) -> tuple[list[str], bool]:
    """Report lines for every provider, and whether all of them are OK."""
    lines: list[str] = []
    all_ok = True
    for target in TARGETS:
        label = f"{target.label:9}"
        name = next((n for n in target.names if n in env), None)
        if name is None:
            lines.append(f"{label} no {' or '.join(target.names)} in .env")
            all_ok = False
            continue
        entry = env[name]
        if not entry.value:
            lines.append(f"{label} {name} is empty")
            all_ok = False
            continue
        problems = [p for p in entry.problems if p != "is empty"]
        note = f" ({name} {', '.join(problems)}; tested with that fixed)" if problems else ""
        if dry_run:
            line = f"{label} {name} found, length {len(entry.value)}{note} [dry run, no request]"
        else:
            status = check(target, entry.value, opener)
            all_ok = all_ok and status.startswith("OK")
            line = f"{label} {status}{note}"
        lines.append(line.replace(entry.value, "[REDACTED]"))
    return lines, all_ok


def main(argv: Sequence[str] | None = None, opener: Opener | None = None) -> int:
    """Command line entry: exit 0 if every provider is OK (or in a dry run), else 1."""
    parser = argparse.ArgumentParser(description="Check that the API keys in .env are accepted.")
    parser.add_argument("env_file", nargs="?", type=Path, default=_DEFAULT_ENV)
    parser.add_argument("--dry-run", action="store_true", help="parse .env but make no request")
    args = parser.parse_args(argv)
    try:
        env = parse_env(args.env_file.read_text(encoding="utf-8"))
    except OSError as error:
        print(f"cannot read {args.env_file}: {error.strerror}", file=sys.stderr)
        return 1
    print("key-like names found in .env:", ", ".join(sorted(env)) or "none")
    lines, ok = run(env, opener or _open, dry_run=args.dry_run)
    print("\n".join(lines))
    return 0 if ok else 1


_DEFAULT_ENV = Path(__file__).resolve().parent.parent / ".env"


def _open(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
    return cast("AbstractContextManager[HasStatus]", urllib.request.urlopen(request, timeout=20))


if __name__ == "__main__":
    sys.exit(main())
