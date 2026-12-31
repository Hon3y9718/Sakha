"""Paired devices and pending pairing codes in the local SQLite file; only hashes are kept."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentos.core.devices import (
    CHARACTERS,
    LAYOUTS,
    MODES,
    PAIRING_CODE_TTL_MILLIS,
    THEMES,
    DeviceKind,
    DeviceStoreError,
    assistant_name,
    credential_matches,
    device_name,
    hash_credential,
    new_pairing_code,
    new_token,
    one_of,
)
from agentos.core.time import Clock, Timestamp
from agentos.store.database import open_private_database

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pairing_codes (
    code_hash TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    paired_at INTEGER NOT NULL,
    last_seen INTEGER,
    revoked_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS devices_active_name ON devices (name) WHERE revoked_at IS NULL;
"""
# Columns added after the first release; a file made before them gets them when it is opened.
_SETTING_COLUMNS = {
    "theme": "'concierge'",
    "mode": "'system'",
    "layout": "'sidebar'",
    "assistant_name": "'AgentOS'",
    "character": "'clay'",
}
_COLUMNS = "name, kind, paired_at, last_seen, theme, mode, layout, assistant_name, character, id"


@dataclass(frozen=True, slots=True)
class Device:
    """A paired device as listed: no token and no hash."""

    name: str
    kind: DeviceKind
    paired_at: Timestamp
    last_seen: Timestamp | None
    theme: str = "concierge"
    mode: str = "system"
    layout: str = "sidebar"
    assistant_name: str = "AgentOS"
    character: str = "clay"
    id: int = 0


@dataclass(frozen=True, slots=True)
class PairedDevice:
    """The result of redeeming a code. `token` is shown once and kept nowhere."""

    name: str
    kind: DeviceKind
    token: str


class SqliteDeviceStore:
    """Devices and pairing codes in one SQLite file, created readable only by its owner."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self._clock = clock
        with _guard(f"cannot open the device store {str(path)!r}"):
            self._db = open_private_database(path, _SCHEMA)
            self._add_missing_columns()

    def create_pairing_code(self, name: str, kind: DeviceKind) -> str:
        """Makes a code, valid 10 minutes and once, for a new device; returns it plain."""
        name = device_name(name)
        code = new_pairing_code()
        now = self._clock.now().millis
        with _guard("cannot make a pairing code"), self._db:
            if self._active_name_exists(name):
                raise DeviceStoreError(f"a device named {name!r} is already paired")
            self._delete_expired_codes(now)
            self._db.execute(
                "INSERT INTO pairing_codes (code_hash, name, kind, created_at) VALUES (?, ?, ?, ?)",
                (hash_credential(code), name, kind.value, now),
            )
        return code

    def redeem_code(self, code: str, kind: DeviceKind | None = None) -> PairedDevice | None:
        """Turns a valid code into a device with a new token, shown only here.

        An expired, used or unknown code gives `None`, all the same. With `kind`, a code made for
        another kind also gives `None` and stays valid.
        """
        now = self._clock.now().millis
        with _guard("cannot pair the device"), self._db:
            self._delete_expired_codes(now)
            rows = self._db.execute("SELECT code_hash, name, kind FROM pairing_codes").fetchall()
            matches = [
                row
                for row in rows
                if credential_matches(row[0], code) and (kind is None or row[2] == kind.value)
            ]
            if not matches:
                return None
            code_hash, name, made_for = matches[0]
            self._db.execute("DELETE FROM pairing_codes WHERE code_hash = ?", (code_hash,))
            if self._active_name_exists(name):
                raise DeviceStoreError(f"a device named {name!r} is already paired")
            token = new_token()
            self._db.execute(
                "INSERT INTO devices (name, kind, token_hash, paired_at) VALUES (?, ?, ?, ?)",
                (name, made_for, hash_credential(token), now),
            )
        return PairedDevice(name, DeviceKind(made_for), token)

    def lookup(self, token: str) -> Device | None:
        """The active device holding `token`, with its last seen time updated, else `None`."""
        now = self._clock.now().millis
        with _guard("cannot look up the device"), self._db:
            rows = self._db.execute(
                f"SELECT id, token_hash, {_COLUMNS} FROM devices WHERE revoked_at IS NULL"
            ).fetchall()
            # Every hash is compared, so the time does not show how close a guess was.
            hits = [row for row in rows if credential_matches(row[1], token)]
            if not hits:
                return None
            device_id, _, *fields = hits[0]
            self._db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (now, device_id))
        return _device(fields, Timestamp(now))

    def list_devices(self) -> list[Device]:
        """The active devices, oldest first."""
        with _guard("cannot list the devices"):
            rows = self._db.execute(
                f"SELECT {_COLUMNS} FROM devices WHERE revoked_at IS NULL ORDER BY id"
            ).fetchall()
        return [_device(row) for row in rows]

    def set_look(self, name: str, theme: str, mode: str, layout: str) -> bool:
        """Saves the look of the active device with this name; whether there was one.

        Raises `DeviceSettingError` for any value that is not exactly an allowed one.
        """
        values = (
            one_of("theme", theme, THEMES),
            one_of("mode", mode, MODES),
            one_of("layout", layout, LAYOUTS),
        )
        return self._save(name, "theme = ?, mode = ?, layout = ?", values)

    def set_assistant(self, name: str, assistant: str, character: str) -> bool:
        """Saves the assistant's name and character for the active device with this name."""
        values = (assistant_name(assistant), one_of("character", character, CHARACTERS))
        return self._save(name, "assistant_name = ?, character = ?", values)

    def revoke(self, name: str) -> bool:
        """Revokes the active device with this name at once; whether there was one."""
        name = device_name(name)
        with _guard("cannot revoke the device"), self._db:
            changed = self._db.execute(
                "UPDATE devices SET revoked_at = ? WHERE name = ? AND revoked_at IS NULL",
                (self._clock.now().millis, name),
            ).rowcount
        return changed == 1

    def close(self) -> None:
        """Closes the file. Using the store afterwards raises `DeviceStoreError`."""
        self._db.close()

    def _save(self, name: str, assignments: str, values: tuple[str, ...]) -> bool:
        name = device_name(name)
        with _guard("cannot save the setting"), self._db:
            changed = self._db.execute(
                f"UPDATE devices SET {assignments} WHERE name = ? AND revoked_at IS NULL",
                (*values, name),
            ).rowcount
        return changed == 1

    def _add_missing_columns(self) -> None:
        have = {row[1] for row in self._db.execute("PRAGMA table_info(devices)")}
        for column, default in _SETTING_COLUMNS.items():
            if column not in have:
                self._db.execute(
                    f"ALTER TABLE devices ADD COLUMN {column} TEXT NOT NULL DEFAULT {default}"
                )
        self._db.commit()

    def _active_name_exists(self, name: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM devices WHERE name = ? AND revoked_at IS NULL", (name,)
        ).fetchone()
        return row is not None

    def _delete_expired_codes(self, now: int) -> None:
        self._db.execute(
            "DELETE FROM pairing_codes WHERE created_at + ? <= ?", (PAIRING_CODE_TTL_MILLIS, now)
        )


def _device(row: Sequence[Any], last_seen: Timestamp | None = None) -> Device:
    name, kind, paired_at, seen, *settings = row
    if last_seen is None and seen is not None:
        last_seen = Timestamp(seen)
    return Device(name, DeviceKind(kind), Timestamp(paired_at), last_seen, *settings)


@contextmanager
def _guard(what: str) -> Generator[None]:
    try:
        yield
    except (OSError, sqlite3.Error) as error:
        raise DeviceStoreError(f"{what}: {error}") from None
