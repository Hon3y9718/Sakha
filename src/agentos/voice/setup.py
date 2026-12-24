"""Downloads the voice models after a yes, checks each against its pinned SHA-256, audits it.

A zip model is unpacked only after its hash matches, and only if no entry could land outside
the model folder.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import uuid
import zipfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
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
_SYMLINK = 0o120000
_FILE_TYPE_MASK = 0o170000

type ModelOutcome = Literal["downloaded", "declined", "hash_mismatch", "failed", "unpack_failed"]


class SetupError(Exception):
    """A model entry is not a plain https host and file with a SHA-256."""


class UnsafeZipError(Exception):
    """A zip entry would land outside the model folder."""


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
    redirect_host: str | None = None  # the one host a single redirect may lead to
    unpack: bool = False  # a zip to unpack into a folder named like the zip

    def __post_init__(self) -> None:
        if not _HOST.fullmatch(self.host):
            raise SetupError(f"model host {self.host!r} must be a plain host name")
        if self.redirect_host is not None and not _HOST.fullmatch(self.redirect_host):
            raise SetupError(f"redirect host {self.redirect_host!r} must be a plain host name")
        if self.unpack and not self.path.endswith(".zip"):
            raise SetupError("only a .zip model can be unpacked")
        if not _PATH.fullmatch(self.path) or ".." in self.path.split("/"):
            raise SetupError(f"model file {self.path!r} must be a plain relative file path")
        if not _SHA256.fullmatch(self.sha256):
            raise SetupError("model hash must be 64 lowercase hex digits")

    @property
    def name(self) -> str:
        """The file name it is stored under."""
        return self.path.rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        """The folder a zip is unpacked into: the file name without `.zip`."""
        return self.name.removesuffix(".zip")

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
    file is deleted. Each download and unpack is audited. Models that are all present ask nothing.
    """
    folder = home / "voice"
    todo = [m for m in models if not _is_present(folder, m)]
    if not todo:
        return []
    missing = [m for m in todo if not _has_good_file(folder / m.name, m.sha256)]
    declined = bool(missing) and not await ask(_question(missing))
    results: list[ModelResult] = []
    for model in todo:
        if model in missing:
            if declined:
                results.append(ModelResult(model.name, "declined"))
                continue
            downloaded = await _download(model, folder, downloader)
            _record(audit, clock, user, model, "voice_model_download", downloaded)
            if downloaded != "downloaded":
                results.append(ModelResult(model.name, downloaded))
                continue
        if not model.unpack:
            results.append(ModelResult(model.name, "downloaded"))
        elif _unpack(model, folder):
            _record(audit, clock, user, model, "voice_model_unpack", "unpacked")
            results.append(ModelResult(model.name, "downloaded"))
        else:
            _record(audit, clock, user, model, "voice_model_unpack", "unpack_failed")
            results.append(ModelResult(model.name, "unpack_failed"))
    return results


def _is_present(folder: Path, model: ModelEntry) -> bool:
    if not _has_good_file(folder / model.name, model.sha256):
        return False
    return not model.unpack or (folder / model.folder).is_dir()


async def _download(
    model: ModelEntry, folder: Path, downloader: Downloader
) -> Literal["downloaded", "hash_mismatch", "failed"]:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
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
    kind: str,
    result: str,
) -> None:
    outcome: Outcome = "ok" if result in ("downloaded", "unpacked") else "error"
    audit.append(
        AuditEvent(
            id=uuid.uuid7(),
            at=clock.now(),
            user=user,
            task=None,
            actor=Actor("user", "voice_setup"),
            kind=kind,
            outcome=outcome,
            detail={
                "host": model.host,
                "file": model.path,
                "sha256": model.sha256,
                "result": result,
            },
        )
    )


def _unpack(model: ModelEntry, folder: Path) -> bool:
    """Unpacks the checked zip into a temporary folder, then renames it to `<folder>/<name>`."""
    temporary = folder / f".{model.folder}.unpack"
    shutil.rmtree(temporary, ignore_errors=True)
    try:
        temporary.mkdir(mode=0o700)
        with zipfile.ZipFile(folder / model.name) as archive:
            _extract(archive, temporary, model.folder)
        temporary.replace(folder / model.folder)
    except zipfile.BadZipFile, OSError, UnsafeZipError:
        shutil.rmtree(temporary, ignore_errors=True)
        return False
    return True


def _extract(archive: zipfile.ZipFile, target: Path, top: str) -> None:
    """Writes every entry under `target`, dropping a shared top folder named `top`."""
    entries = archive.infolist()
    strip = all(PurePosixPath(i.filename).parts[:1] == (top,) for i in entries)
    root = target.resolve()
    for info in entries:
        parts = PurePosixPath(info.filename.replace("\\", "/")).parts
        if (
            info.filename.startswith(("/", "\\"))
            or ".." in parts
            or (info.external_attr >> 16) & _FILE_TYPE_MASK == _SYMLINK
        ):
            raise UnsafeZipError
        if strip:
            parts = parts[1:]
        if not parts:
            continue
        path = target.joinpath(*parts)
        if not path.resolve().is_relative_to(root):
            raise UnsafeZipError
        if info.is_dir():
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            continue
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with archive.open(info) as source, path.open("wb") as out:
            shutil.copyfileobj(source, out)
