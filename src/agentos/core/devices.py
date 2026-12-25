"""Devices that may use the server: names, pairing codes, tokens and the failed-attempt limiter."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from enum import Enum

from agentos.core.time import Clock, Timestamp

PAIRING_CODE_TTL_MILLIS = 10 * 60_000
# No 0, 1, I, L or O, so a code read aloud or typed from a screen is not misread.
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_CODE_LENGTH = 8
_NAME_MAX = 64
_ASSISTANT_NAME_MAX = 40

THEMES = ("concierge", "command", "studio", "midnight", "clear", "atelier", "grove", "signal")
MODES = ("system", "light", "dark")
LAYOUTS = ("sidebar", "rail")
CHARACTERS = ("clay", "none")

_WINDOW_MILLIS = 10 * 60_000
_REFUSE_AFTER = 10
_REFUSE_MILLIS = 15 * 60_000
_SLOW_AFTER = 3
_FIRST_DELAY_MILLIS = 250
_MAX_DELAY_MILLIS = 5_000
_PRUNE_ABOVE = 1024


class DeviceKind(Enum):
    """A `device` is the user's own desktop or phone; a `client` is another program."""

    DEVICE = "device"
    CLIENT = "client"


class DeviceNameError(ValueError):
    """A device name that is empty, too long or has characters that could hide something."""


class DeviceSettingError(ValueError):
    """A theme, mode, layout, assistant name or character that is not allowed."""


class DeviceStoreError(Exception):
    """The device store cannot be opened or used. Never carries a token or a code."""


def device_name(text: str) -> str:
    """Returns `text` if it is a valid device name; names are refused, never trimmed."""
    if not 1 <= len(text) <= _NAME_MAX:
        raise DeviceNameError(f"a device name is 1 to {_NAME_MAX} characters")
    if text != text.strip() or not text.isprintable():
        raise DeviceNameError(
            "a device name has no control, invisible or odd space characters, "
            "and no space at either end"
        )
    return text


def assistant_name(text: str) -> str:
    """Returns `text` if it is a valid assistant name; names are refused, never trimmed."""
    if not 1 <= len(text) <= _ASSISTANT_NAME_MAX:
        raise DeviceSettingError(f"the name is 1 to {_ASSISTANT_NAME_MAX} characters")
    if text != text.strip() or not text.isprintable():
        raise DeviceSettingError(
            "the name has no control or invisible characters and no space at either end"
        )
    return text


def one_of(setting: str, text: str, allowed: tuple[str, ...]) -> str:
    """Returns `text` if it is exactly one of `allowed`."""
    if text not in allowed:
        raise DeviceSettingError(f"the {setting} must be one of: {', '.join(allowed)}")
    return text


def new_token() -> str:
    """A new device token: 256 bits from the operating system's random source."""
    return secrets.token_urlsafe(32)


def new_pairing_code() -> str:
    """A new one-time code, 8 characters (40 bits); the limiter makes guessing it hopeless."""
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


def hash_credential(secret: str) -> str:
    """The SHA-256 of a token or code.

    A plain fast hash is enough because the input is random and long (a slow password hash
    would only guard guessable secrets); a copy of the database still does not reveal it.
    """
    return hashlib.sha256(secret.encode()).hexdigest()


def credential_matches(stored_hash: str, presented: str) -> bool:
    """Whether `presented` hashes to `stored_hash`, taking the same time near-miss or not."""
    return hmac.compare_digest(stored_hash.encode(), hash_credential(presented).encode())


def code_is_valid_at(created: Timestamp, now: Timestamp) -> bool:
    """A pairing code is valid until exactly 10 minutes after it was made."""
    return now.millis < created.millis + PAIRING_CODE_TTL_MILLIS


@dataclass(frozen=True, slots=True)
class Verdict:
    """What to do with a request from an address that has failed before."""

    refused: bool
    delay_millis: int
    retry_after_millis: int


class FailureLimiter:
    """Slows and then refuses an address that keeps presenting wrong tokens or codes.

    Ten failures within ten minutes refuse the address for fifteen. It returns the verdict
    as data; the caller sleeps or answers. State is in memory and starts empty on restart.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._failures: dict[str, list[int]] = {}
        self._refused_until: dict[str, int] = {}

    def check(self, address: str) -> Verdict:
        """The verdict for a request that has not failed yet."""
        now = self._clock.now().millis
        return self._verdict(address, now)

    def record_failure(self, address: str) -> Verdict:
        """Counts a failed attempt and returns the verdict for the next one."""
        now = self._clock.now().millis
        if self._verdict(address, now).refused:
            return self._verdict(address, now)  # trying again does not lengthen the wait
        if len(self._failures) > _PRUNE_ABOVE:
            self._prune(now)
        recent = [t for t in self._failures.get(address, []) if now - t < _WINDOW_MILLIS]
        recent.append(now)
        if len(recent) >= _REFUSE_AFTER:
            self._failures.pop(address, None)
            self._refused_until[address] = now + _REFUSE_MILLIS
        else:
            self._failures[address] = recent
        return self._verdict(address, now)

    def tracked_addresses(self) -> int:
        """How many addresses are remembered."""
        return len(self._failures) + len(self._refused_until)

    def _verdict(self, address: str, now: int) -> Verdict:
        until = self._refused_until.get(address, 0)
        if until > now:
            return Verdict(True, 0, until - now)
        count = sum(1 for t in self._failures.get(address, []) if now - t < _WINDOW_MILLIS)
        if count < _SLOW_AFTER:
            return Verdict(False, 0, 0)
        delay = min(_FIRST_DELAY_MILLIS * 2 ** (count - _SLOW_AFTER), _MAX_DELAY_MILLIS)
        return Verdict(False, delay, 0)

    def _prune(self, now: int) -> None:
        self._failures = {
            a: [t for t in times if now - t < _WINDOW_MILLIS] for a, times in self._failures.items()
        }
        self._failures = {a: times for a, times in self._failures.items() if times}
        self._refused_until = {a: u for a, u in self._refused_until.items() if u > now}
