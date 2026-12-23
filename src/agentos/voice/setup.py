"""Downloads the voice models after a yes, checks each against its pinned SHA-256, audits it."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from agentos.core.audit import Actor, AuditEvent, AuditLog, Outcome
from agentos.core.ids import UserId
from agentos.core.time import Clock

_HOST = re.compile(
    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*", re.IGNORECASE
)
_PATH = re.compile(r"[A-Za-z0-9_.+-]+(/[A-Za-z0-9_.+-]+)*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1024 * 1024

type ModelOutcome = Literal["downloaded", "declined", "hash_mismatch", "failed"]


class SetupError(Exception):
    """A model entry is not a plain https host and file with a SHA-256."""


class DownloadError(Exception):
    """A download failed or was cut off. The message never repeats anything the server sent."""


class Downloader(Protocol):
    """Fetches one https address into a file."""

    async def fetch(self, url: str, dest: Path) -> None:
        """Writes the body to `dest`, or raises `DownloadError` (a partial file may remain)."""
        ...


type Ask = Callable[[str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class ModelEntry:
    """One model: where it comes from, what it is, and the hash its bytes must have."""

    host: str
    path: str
    size_bytes: int
    license: str
    sha256: str

    def __post_init__(self) -> None:
        if not _HOST.fullmatch(self.host):
            raise SetupError(f"model host {self.host!r} must be a plain host name")
        if not _PATH.fullmatch(self.path) or ".." in self.path.split("/"):
            raise SetupError(f"model file {self.path!r} must be a plain relative file path")
        if not _SHA256.fullmatch(self.sha256):
            raise SetupError("model hash must be 64 lowercase hex digits")

    @property
    def name(self) -> str:
        """The file name it is stored under."""
        return self.path.rsplit("/", 1)[-1]

    @property
    def url(self) -> str:
        return f"https://{self.host}/{self.path}"


@dataclass(frozen=True, slots=True)
class ModelResult:
    """What happened to one model that was missing."""

    name: str
    outcome: ModelOutcome


async def run_setup(
    models: Sequence[ModelEntry],
    home: Path,
    downloader: Downloader,
    ask: Ask,
    audit: AuditLog,
    clock: Clock,
    user: UserId,
) -> list[ModelResult]:
    """Downloads every missing model into `<home>/voice/`, after one yes from the user.

    A file already there with the right hash is left alone; with a wrong hash it counts as
    missing. A file is moved into place only after its hash matches; otherwise the partial
    file is deleted. Each download is audited. Models that are all present ask nothing.
    """
    folder = home / "voice"
    missing = [m for m in models if not _has_good_file(folder / m.name, m.sha256)]
    if not missing:
        return []
    if not await ask(_question(missing)):
        return [ModelResult(m.name, "declined") for m in missing]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    results: list[ModelResult] = []
    for model in missing:
        outcome = await _download(model, folder, downloader)
        _record(audit, clock, user, model, outcome)
        results.append(ModelResult(model.name, outcome))
    return results


async def _download(
    model: ModelEntry, folder: Path, downloader: Downloader
) -> Literal["downloaded", "hash_mismatch", "failed"]:
    temporary = folder / f".{model.name}.part"
    temporary.unlink(missing_ok=True)
    try:
        try:
            await downloader.fetch(model.url, temporary)
        except DownloadError:
            return "failed"
        if not _has_good_file(temporary, model.sha256):
            return "hash_mismatch"
        temporary.replace(folder / model.name)
        return "downloaded"
    finally:
        temporary.unlink(missing_ok=True)


def _has_good_file(path: Path, sha256: str) -> bool:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(_CHUNK):
                digest.update(chunk)
    except FileNotFoundError:
        return False
    return digest.hexdigest() == sha256


def _question(missing: Sequence[ModelEntry]) -> str:
    lines = ["These voice models will be downloaded:"]
    lines += [f"  {m.host}/{m.path}, {m.size_bytes} bytes, license {m.license}" for m in missing]
    return "\n".join(lines) + "\nDownload them?"


def _record(
    audit: AuditLog,
    clock: Clock,
    user: UserId,
    model: ModelEntry,
    result: ModelOutcome,
) -> None:
    outcome: Outcome = "ok" if result == "downloaded" else "error"
    audit.append(
        AuditEvent(
            id=uuid.uuid7(),
            at=clock.now(),
            user=user,
            task=None,
            actor=Actor("user", "voice_setup"),
            kind="voice_model_download",
            outcome=outcome,
            detail={
                "host": model.host,
                "file": model.path,
                "sha256": model.sha256,
                "result": result,
            },
        )
    )
