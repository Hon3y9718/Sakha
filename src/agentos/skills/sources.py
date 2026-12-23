"""Where a skill may be fetched from: the address parser (docs/PLAN.md, CHAT 12 and 13)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import SplitResult, urlsplit

from agentos.skills.skill import is_plain

MAX_ADDRESS = 2048

_HOST = re.compile(r"[a-z0-9][a-z0-9.-]*")
_NAME = re.compile(r"[A-Za-z0-9._-]+")
_SEGMENT = re.compile(r"[A-Za-z0-9._+~-]+")
_DOTS = {".", ".."}
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+~-]*")
MAX_REF = 200


class SourceError(Exception):
    """An address is not one a skill may be fetched from. The message says why."""


@dataclass(frozen=True)
class GitSource:
    """A repository on github.com or gitlab.com; `ref` and `folder` are None when not given."""

    host: Literal["github.com", "gitlab.com"]
    owner: str
    repo: str
    ref: str | None
    folder: str | None


@dataclass(frozen=True)
class WebSource:
    """A `.zip`, `.tar.gz` or `SKILL.md` at any https address, as a normalised address."""

    url: str
    host: str
    kind: Literal["zip", "tar.gz", "skill_md"]


@dataclass(frozen=True)
class CloneSource:
    """A repository on any https host, fetched with a sandboxed clone.

    `ref` is a branch or tag name, or None for the default branch.
    """

    host: str
    url: str
    ref: str | None

    def __post_init__(self) -> None:
        # A ref must never be readable as a command option.
        if self.ref is not None and not (
            _REF.fullmatch(self.ref) and ".." not in self.ref and len(self.ref) <= MAX_REF
        ):
            raise SourceError("the branch or tag name has characters that are not allowed")


type Source = GitSource | WebSource


def parse_source(text: str) -> Source:
    """The source `text` names, or `SourceError` saying why not. Nothing is connected to."""
    parts, host = _split(text.strip())
    segments = parts.path.split("/")[1:]
    repository = None
    if host == "github.com":
        repository = _repository("github.com", segments)
    elif host == "gitlab.com":
        repository = _repository("gitlab.com", segments)
    return repository or _web_source(host, parts.path, segments[-1])


def parse_clone_source(text: str) -> CloneSource:
    """The repository an `https://<host>/<path>.git[#<ref>]` address names, or `SourceError`."""
    address, _, ref = text.strip().partition("#")
    parts, host = _split(address)
    segments = parts.path.split("/")[1:]
    if (
        not segments[-1].endswith(".git")
        or segments[-1] == ".git"
        or not all(_SEGMENT.fullmatch(part) for part in segments)
    ):
        raise SourceError("not a git address: it must end in .git, with plain path names")
    return CloneSource(host, f"https://{host}{parts.path}", ref or None)


def _split(address: str) -> tuple[SplitResult, str]:
    """The checks every address passes: plain https on port 443, no login, a good host name."""
    if len(address) > MAX_ADDRESS:
        raise SourceError(f"the address is too long (over {MAX_ADDRESS} characters)")
    if not is_plain(address) or any(char.isspace() for char in address):
        raise SourceError("the address must not contain spaces, control or hiding characters")
    if not address.lower().startswith("https://"):
        raise SourceError("only https:// addresses are accepted (not http, ssh or a bare name)")
    if "?" in address or "#" in address:
        raise SourceError("the address must not have a query or a fragment")
    parts = urlsplit(address)
    if "@" in parts.netloc:
        raise SourceError("the address must not contain a user or password")
    try:
        port = parts.port
    except ValueError:
        port = -1
    if port not in (None, 443):
        raise SourceError("only the https port 443 is accepted")
    host = parts.hostname or ""
    if not _HOST.fullmatch(host):
        raise SourceError("the address has no valid host name")
    if _DOTS & set(parts.path.split("/")[1:]):
        raise SourceError("unsafe path: '.' and '..' are not allowed")
    return parts, host


def hosts_to_contact(source: Source) -> tuple[str, ...]:
    """Every host fetching `source` connects to, for the user to approve first."""
    if isinstance(source, WebSource):
        return (source.host,)
    if source.host == "github.com":
        return ("api.github.com", "codeload.github.com")
    return ("gitlab.com",)


def _repository(host: Literal["github.com", "gitlab.com"], segments: list[str]) -> GitSource | None:
    """The repository the path names, None if it is not one, `SourceError` if it is unsafe."""
    if segments[-1:] == [""]:
        segments = segments[:-1]
    if len(segments) < 2 or not all(_NAME.fullmatch(part) for part in segments[:2]):
        return None
    owner, repo, *rest = segments
    if host == "gitlab.com" and rest:  # GitLab puts "-" before "tree"
        if rest[0] != "-":
            return None
        rest = rest[1:]
        if not rest:
            return None
    if not rest:
        return GitSource(host, owner, repo, None, None)
    if rest[0] != "tree" or len(rest) < 2:
        return None
    if not all(_SEGMENT.fullmatch(part) for part in rest[1:]):
        raise SourceError(
            "unsafe path: a branch or folder name has characters that are not allowed"
        )
    return GitSource(host, owner, repo, rest[1], "/".join(rest[2:]) or None)


def _web_source(host: str, path: str, last: str) -> WebSource:
    kind: Literal["zip", "tar.gz", "skill_md"] | None = None
    if last == "SKILL.md":
        kind = "skill_md"
    elif last.endswith(".tar.gz") and last != ".tar.gz":
        kind = "tar.gz"
    elif last.endswith(".zip") and last != ".zip":
        kind = "zip"
    if kind is None:
        raise SourceError(
            "not a repository address on github.com or gitlab.com, and not an address "
            "ending in .zip, .tar.gz or SKILL.md"
        )
    return WebSource(f"https://{host}{path}", host, kind)
