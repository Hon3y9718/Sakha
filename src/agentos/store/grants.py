"""The `[grants]` block of config.toml: which folders the user allowed, how far, when and where."""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
import uuid
from pathlib import Path
from typing import cast

import tomlkit
from pydantic import BaseModel, ConfigDict, ValidationError

from agentos.core.audit import Actor, AuditEvent, AuditLog, Outcome
from agentos.core.escape import escape_for_display
from agentos.core.grants import Grant, Mode, refusal
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Clock, Timestamp

CONFIG_FILE = "config.toml"
MAX_CHANNEL_CHARS = 64


class GrantError(Exception):
    """A grant could not be added, because the folder is refused or the file cannot be written."""


class GrantStore:
    """Reads and changes the `[grants]` block of `config.toml`; only this class writes it.

    Every change and every refusal is audited. The rest of the file is never touched.
    """

    def __init__(
        self,
        home: Path,
        *,
        user_home: Path,
        user: UserId,
        clock: Clock,
        audit: AuditLog,
    ) -> None:
        self._file = home / CONFIG_FILE
        self._user_home = _parts(os.path.realpath(user_home))
        self._agentos_home = _parts(os.path.realpath(home))
        self._user = user
        self._clock = clock
        self._audit = audit

    def load(self) -> tuple[list[Grant], list[str]]:
        """The usable grants and a warning for each entry or file that was ignored.

        A malformed entry, one that is not a folder, and one that names a place that may never
        be granted are never applied; the last kind is also audited.
        """
        grants, warnings = self._read()
        for _, path in warnings:
            if path is not None:
                self._record(
                    "grant_refused", "denied", Actor("system", "grants"), path, None, "file"
                )
        return grants, [warning for warning, _ in warnings]

    def add(self, path: Path, mode: Mode, channel: str) -> Grant:
        """Saves a grant (replacing the mode if the folder is already granted) and returns it.

        Raises `GrantError` if the folder may never be granted or the file cannot be written.
        """
        actor = Actor("user", channel)
        real = self._checked(path, mode, channel, actor)
        grant = Grant(real, mode, self._clock.now(), channel)
        kept = [g for g in self._read()[0] if g.path != real]
        self._save([*kept, grant], actor, real, mode, channel)
        return grant

    def hold(self, path: Path, mode: Mode, channel: str) -> Grant:
        """Audits a grant that is kept in memory only (this session, or one call); saves nothing.

        Raises `GrantError` under the same rules as `add`.
        """
        actor = Actor("user", channel)
        real = self._checked(path, mode, channel, actor)
        self._record("grant_added", "ok", actor, real, mode, channel, saved=False)
        return Grant(real, mode, self._clock.now(), channel)

    def release(self, path: str, mode: Mode, channel: str) -> None:
        """Audits that a grant kept in memory only was removed; nothing is saved."""
        self._record(
            "grant_removed", "ok", Actor("user", channel), path, mode, channel, saved=False
        )

    def deny(self, path: Path, mode: Mode, channel: str) -> None:
        """Audits that the user said no to a folder; nothing is granted or remembered."""
        self._record(
            "grant_refused", "denied", Actor("user", channel), os.path.realpath(path), mode, channel
        )

    def remove(self, path: Path, channel: str) -> bool:
        """Deletes a grant; False if the folder was not granted."""
        real = os.path.realpath(path)
        grants = self._read()[0]
        kept = [g for g in grants if g.path != real]
        if len(kept) == len(grants):
            return False
        old = next(g for g in grants if g.path == real)
        self._save(kept, Actor("user", channel), real, old.mode, channel, removed=True)
        return True

    def _checked(self, path: Path, mode: Mode, channel: str, actor: Actor) -> str:
        """The resolved folder, if it may be granted; otherwise audits the refusal and raises."""
        if not channel.isprintable() or not 0 < len(channel) <= MAX_CHANNEL_CHARS:
            raise GrantError("the channel must be short printable text")
        if not path.is_absolute():
            raise GrantError(f"{escape_for_display(str(path))} must be an absolute path")
        real = os.path.realpath(path)
        shown = escape_for_display(real)
        if (why := self._refusal(real)) is not None:
            self._record("grant_refused", "denied", actor, real, mode, channel)
            raise GrantError(f"{shown} cannot be granted: {why}")
        if not os.path.isdir(real):
            raise GrantError(f"{shown} is not a folder")
        return real

    def _refusal(self, real: str) -> str | None:
        return refusal(_parts(real), home=self._user_home, agentos_home=self._agentos_home)

    def _read(self) -> tuple[list[Grant], list[tuple[str, str | None]]]:
        """The grants and the warnings; a warning has the refused path when it was refused."""
        try:
            data = tomllib.loads(self._file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return [], []
        except OSError, UnicodeDecodeError, tomllib.TOMLDecodeError:
            return [], [(f"{CONFIG_FILE} could not be read, so no folder grants apply", None)]
        block = cast("object", data.get("grants", {}))
        entries = (
            cast("dict[str, object]", block).get("folder", []) if isinstance(block, dict) else None
        )
        if not isinstance(entries, list):
            return [], [(f"{CONFIG_FILE} has no list of grants, so no folder grants apply", None)]
        found: dict[str, Grant] = {}
        warnings: list[tuple[str, str | None]] = []
        for number, entry in enumerate(cast("list[object]", entries), 1):
            grant = _parse(entry)
            if grant is None:
                warnings.append(
                    (f"grant {number} in {CONFIG_FILE} is malformed and was ignored", None)
                )
                continue
            real = os.path.realpath(grant.path)
            why = self._refusal(grant.path) or self._refusal(real)
            if why is not None:
                shown = escape_for_display(grant.path)
                warnings.append((f"grant {shown} in {CONFIG_FILE} was ignored: {why}", real))
            elif not os.path.isdir(real):
                shown = escape_for_display(grant.path)
                warnings.append(
                    (f"grant {shown} in {CONFIG_FILE} is not a folder and was ignored", None)
                )
            else:
                found[real] = Grant(real, grant.mode, grant.given_at, grant.channel)
        return list(found.values()), warnings

    def _save(
        self,
        grants: list[Grant],
        actor: Actor,
        path: str,
        mode: Mode,
        channel: str,
        *,
        removed: bool = False,
    ) -> None:
        kind = "grant_removed" if removed else "grant_added"
        try:
            self._write(grants)
        except OSError:
            self._record(kind, "error", actor, path, mode, channel)
            raise GrantError(f"{CONFIG_FILE} could not be written") from None
        self._record(kind, "ok", actor, path, mode, channel)

    def _write(self, grants: list[Grant]) -> None:
        """Replaces the file in one step; the new file is private before it holds anything."""
        try:
            old = self._file.read_text(encoding="utf-8")
        except FileNotFoundError:
            old = ""
        except UnicodeDecodeError:
            raise OSError("the config file cannot be read, so it was left as it was") from None
        text = _with_grants(old, grants)
        self._file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=self._file.parent, prefix=".grants-")  # mode 0600
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(text)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self._file)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _record(
        self,
        kind: str,
        outcome: Outcome,
        actor: Actor,
        path: str,
        mode: Mode | None,
        channel: str,
        *,
        saved: bool | None = None,
    ) -> None:
        detail: JsonObject = {"path": path, "channel": channel}
        if mode is not None:
            detail["mode"] = mode
        if saved is not None:
            detail["saved"] = saved
        self._audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=self._clock.now(),
                user=self._user,
                task=None,
                actor=actor,
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )


_MARKER = "# Folder grants. AgentOS writes this block; change it with /folders.\n"
_HEADER = re.compile(r"^\s*\[\[?\s*([^\]\s.]+)[^\]]*\]\]?\s*(?:#.*)?$")


def _is_grants_header(line: str) -> bool | None:
    """True for a `[grants...]` header, False for another header, None for any other line."""
    found = _HEADER.match(line)
    return None if found is None else found.group(1).strip("\"'") == "grants"


def _is_filler(line: str) -> bool:
    return not line.strip() or line.lstrip().startswith("#")


def _with_grants(text: str, grants: list[Grant]) -> str:
    """The config text with its grants block replaced; every other line stays exactly as it was.

    Comments just above the next table belong to that table, so they stay. Raises `OSError` if
    the text is not valid TOML or the result would differ anywhere but in the grants.
    """
    block = (
        _MARKER
        + tomlkit.dumps(
            {
                "grants": {
                    "folder": [
                        {
                            "path": g.path,
                            "mode": g.mode,
                            "given_at": g.given_at.millis,
                            "channel": g.channel,
                        }
                        for g in grants
                    ]
                }
            }
        )
        if grants
        else ""
    )
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    placed = False
    i = 0
    while i < len(lines):
        if _is_grants_header(lines[i]) is not True:
            out.append(lines[i])
            i += 1
            continue
        if out and out[-1] == _MARKER:
            out.pop()
        end = i + 1
        while end < len(lines) and _is_grants_header(lines[end]) is not False:
            end += 1
        keep = end
        if end == len(lines) and not block:
            while out and not out[-1].strip():  # the gap that led up to the removed block
                out.pop()
        while end < len(lines) and keep > i + 1 and _is_filler(lines[keep - 1]):
            keep -= 1  # comments just above the next table belong to it
        if not placed:
            out.append(block)
            placed = True
        out.extend(lines[keep:end])
        i = end
    if not placed and block:
        if out and out[-1].strip():
            out.append("\n" if out[-1].endswith("\n") else "\n\n")
        out.append(block)
    result = "".join(out)
    try:
        before, after = tomllib.loads(text), tomllib.loads(result)
    except tomllib.TOMLDecodeError:
        raise OSError("the config file is not valid, so it was left as it was") from None
    before.pop("grants", None)
    after.pop("grants", None)
    if before != after:
        raise OSError("the config file could not be changed safely, so it was left as it was")
    return result


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


class _Entry(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    path: str
    mode: Mode
    given_at: int
    channel: str


def _parse(entry: object) -> Grant | None:
    """The grant an entry describes, or None if any part of it is missing or the wrong kind."""
    try:
        found = _Entry.model_validate(entry)
    except ValidationError:
        return None
    if not (found.path.startswith("/") and found.path.isprintable()):
        return None
    if not (found.channel.isprintable() and 0 < len(found.channel) <= MAX_CHANNEL_CHARS):
        return None
    return Grant(found.path, found.mode, Timestamp(found.given_at), found.channel)
